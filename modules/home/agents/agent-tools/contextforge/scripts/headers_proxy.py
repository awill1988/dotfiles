"""Proxy an HTTP MCP through stdio, refreshing perimeter headers per request."""

import argparse
import asyncio
import json
import os
import sys

import httpx2
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server import create_proxy


class HeadersHelperAuth(httpx2.Auth):
    def __init__(self, command):
        self.command = command

    async def async_auth_flow(self, request):
        process = await asyncio.create_subprocess_exec(
            *self.command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env={**os.environ, "AVA_MCP_AUTO_SIGN_IN": "0"},
        )
        try:
            output, _ = await asyncio.wait_for(process.communicate(), timeout=30)
        except TimeoutError:
            process.kill()
            await process.wait()
            raise RuntimeError("headers helper timed out") from None
        if process.returncode:
            raise RuntimeError("headers helper failed; authenticate with ava-mcp")
        headers = json.loads(output)
        if not isinstance(headers, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items()):
            raise RuntimeError("headers helper must return a header object")
        request.headers.update(headers)
        yield request


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("a headers helper command is required")
    transport = StreamableHttpTransport(args.url, auth=HeadersHelperAuth(command))
    create_proxy(transport).run(transport="stdio")


if __name__ == "__main__":
    main()
