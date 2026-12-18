#!/usr/bin/env python3
"""On-demand AWS SSM port-forwarding wrapper for temporalio/temporal-mcp (stdio, read-only).

Discovers an online SSM-managed EC2 instance in arro-observability, opens a local
port-forward to temporal.observability.internal:7233, generates a strict YAML
config for staging and production namespaces, and execs/manages `temporal-mcp --stdio`.
"""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional

DEFAULT_AWS_PROFILE = "arro-observability"
DEFAULT_AWS_REGION = "us-west-2"
DEFAULT_WORKLOAD_TAG = "observability-dashboards"
DEFAULT_REMOTE_HOST = "temporal.observability.internal"
DEFAULT_REMOTE_PORT = "7233"
DEFAULT_SSM_DOCUMENT = "AWS-StartPortForwardingSessionToRemoteHost"
DEFAULT_TUNNEL_TIMEOUT = 20.0


def pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def is_port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1.0):
            return True
    except OSError:
        return False


def aws_base_cmd(profile: str, region: str) -> list[str]:
    cmd = ["aws"]
    if profile:
        cmd.extend(["--profile", profile])
    if region:
        cmd.extend(["--region", region])
    return cmd


def resolve_ssm_target(profile: str, region: str, workload_tag: str) -> str:
    explicit = os.environ.get("TEMPORAL_SSM_TARGET", "").strip()
    if explicit:
        return explicit
    cmd = aws_base_cmd(profile, region) + [
        "ssm",
        "describe-instance-information",
        "--filters",
        f"Key=tag:compute:workload,Values={workload_tag}",
        "--query",
        "InstanceInformationList[?PingStatus==`Online`].InstanceId | [0]",
        "--output",
        "text",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False)
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip()
        raise RuntimeError(f"failed to resolve SSM target in {profile}: {detail}")
    instance_id = proc.stdout.strip()
    if not instance_id or instance_id == "None":
        raise RuntimeError(
            f"no Online SSM instance found with tag:compute:workload={workload_tag} "
            f"(profile={profile}, region={region})"
        )
    return instance_id


def render_config_yaml(local_port: int) -> str:
    return (
        "targets:\n"
        "  - name: staging\n"
        "    description: Arro Temporal staging namespace (via SSM port-forward)\n"
        f"    address: 127.0.0.1:{local_port}\n"
        "    namespace: staging\n"
        "\n"
        "  - name: production\n"
        "    description: Arro Temporal production namespace (via SSM port-forward)\n"
        f"    address: 127.0.0.1:{local_port}\n"
        "    namespace: production\n"
    )


def terminate_process(proc: Optional[subprocess.Popen], process_group: bool = False) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        if process_group:
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            if process_group:
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
            proc.wait(timeout=2)
        except OSError:
            pass
    except OSError:
        pass


def main() -> int:
    profile = os.environ.get("AWS_PROFILE", DEFAULT_AWS_PROFILE)
    region = os.environ.get("AWS_REGION", DEFAULT_AWS_REGION)
    workload_tag = os.environ.get("TEMPORAL_SSM_WORKLOAD_TAG", DEFAULT_WORKLOAD_TAG)
    remote_host = os.environ.get("TEMPORAL_REMOTE_HOST", DEFAULT_REMOTE_HOST)
    remote_port = os.environ.get("TEMPORAL_REMOTE_PORT", DEFAULT_REMOTE_PORT)
    ssm_document = os.environ.get("TEMPORAL_SSM_DOCUMENT", DEFAULT_SSM_DOCUMENT)
    tunnel_timeout = float(os.environ.get("TEMPORAL_TUNNEL_TIMEOUT", str(DEFAULT_TUNNEL_TIMEOUT)))

    tunnel_proc: Optional[subprocess.Popen] = None
    mcp_proc: Optional[subprocess.Popen] = None
    tmp_config: Optional[Path] = None

    def handle_signal(signum: int, _frame) -> None:
        terminate_process(mcp_proc)
        terminate_process(tunnel_proc, process_group=True)
        if tmp_config and tmp_config.exists():
            tmp_config.unlink(missing_ok=True)
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    try:
        target_id = resolve_ssm_target(profile, region, workload_tag)
        local_port = pick_free_port()

        tunnel_cmd = aws_base_cmd(profile, region) + [
            "ssm",
            "start-session",
            "--target",
            target_id,
            "--document-name",
            ssm_document,
            "--parameters",
            f"host={remote_host},portNumber={remote_port},localPortNumber={local_port}",
        ]
        tunnel_proc = subprocess.Popen(
            tunnel_cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )

        deadline = time.monotonic() + tunnel_timeout
        while time.monotonic() < deadline:
            if tunnel_proc.poll() is not None:
                err = (tunnel_proc.stderr.read() or b"").decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"SSM port-forward exited early ({tunnel_proc.returncode}): {err}")
            if is_port_open("127.0.0.1", local_port):
                break
            time.sleep(0.25)
        else:
            raise RuntimeError(f"timed out after {tunnel_timeout:.0f}s waiting for SSM tunnel on 127.0.0.1:{local_port}")

        fd, tmp_name = tempfile.mkstemp(prefix="temporal-mcp-", suffix=".yaml")
        tmp_config = Path(tmp_name)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(render_config_yaml(local_port))
        os.chmod(tmp_config, 0o600)

        mcp_cmd = ["temporal-mcp", "--stdio", "--config", str(tmp_config), *sys.argv[1:]]
        mcp_proc = subprocess.Popen(mcp_cmd)
        return mcp_proc.wait()
    except Exception as exc:  # noqa: BLE001
        print(f"temporal-mcp-ssm: {exc}", file=sys.stderr)
        return 1
    finally:
        terminate_process(mcp_proc)
        terminate_process(tunnel_proc, process_group=True)
        if tmp_config and tmp_config.exists():
            tmp_config.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
