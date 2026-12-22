{
  pkgs,
  catalog,
  repo_root,
}:
let
  catalogJson = pkgs.writeText "upgrade-catalog.json" (builtins.toJSON catalog);
in
pkgs.runCommand "upgrade-catalog-check"
  {
    nativeBuildInputs = [ pkgs.python3 ];
  }
  ''
    python3 - "${catalogJson}" "${repo_root}" <<'PY'
    import json
    import pathlib
    import sys

    catalog = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    root = pathlib.Path(sys.argv[2])

    assert isinstance(catalog, dict) and catalog, "upgradeCatalog must be a non-empty object"

    required_targets = {"contextforge", "claude", "codex", "agy", "opencode"}
    missing_targets = required_targets - set(catalog.keys())
    assert not missing_targets, f"upgradeCatalog missing expected targets: {sorted(missing_targets)}"

    tag_index = {}
    for target_id, entry in catalog.items():
        assert isinstance(entry.get("display_name"), str) and entry["display_name"].strip(), target_id
        assert isinstance(entry.get("purpose"), str) and entry["purpose"].strip(), target_id
        tags = entry.get("tags", [])
        assert isinstance(tags, list) and len(tags) > 0, f"{target_id}: tags must be non-empty"
        for tag in tags:
            tag_index.setdefault(tag, []).append(target_id)
        decl_paths = entry.get("declaration_paths", [])
        assert isinstance(decl_paths, list) and len(decl_paths) > 0, f"{target_id}: declaration_paths required"
        for rel in decl_paths:
            assert (root / rel).exists(), f"{target_id}: missing declaration_path {rel}"
        for vendored in entry.get("vendored_artifacts", []):
            rel = vendored["local_path"]
            assert (root / rel).exists(), f"{target_id}: missing vendored_artifact {rel}"

    assert "ai-agents" in tag_index and {"claude", "codex", "agy", "opencode"}.issubset(set(tag_index["ai-agents"]))
    assert "contextforge" in tag_index and "contextforge" in tag_index["contextforge"]
    assert "mcp-servers" in tag_index and len(tag_index["mcp-servers"]) >= 3

    print(f"upgrade-catalog check passed ({len(catalog)} targets, {len(tag_index)} tags)")
    PY

    touch "$out"
  ''
