"""Modrinth API client & Paper/Fabric server JAR resolver with strict compatibility filtering."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

USER_AGENT = "RainyCloudsPanel/2.0 (https://github.com/panchalgarvit/pterolite)"
MODRINTH_API = "https://api.modrinth.com/v2"

_VERSION_CACHE: dict[str, Any] = {"ts": 0, "versions": []}


def _http_get_json(url: str, timeout: float = 10.0) -> Any:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Upstream API HTTP {exc.code}: {raw[:200]}") from exc
    except Exception as exc:
        raise RuntimeError(f"Upstream API error: {exc}") from exc


def detect_server_mc_profile(srv: dict[str, Any]) -> dict[str, Any]:
    """Infer loader (`paper` or `fabric`), target directory, and MC version from server config."""
    try:
        env = json.loads(srv.get("env_json") or "{}")
    except Exception:
        env = {}
    egg_name = str(srv.get("egg_name") or "").lower()
    loader_raw = str(env.get("SERVER_LOADER") or "").lower().strip()
    if not loader_raw:
        if "fabric" in egg_name or "fabric" in str(srv.get("startup_command") or "").lower():
            loader_raw = "fabric"
        else:
            loader_raw = "paper"

    if loader_raw == "fabric":
        loader = "fabric"
        project_type = "mod"
        target_dir = "/mods"
        compatible_loaders = ["fabric"]
    else:
        loader = "paper"
        project_type = "plugin"
        target_dir = "/plugins"
        compatible_loaders = ["paper", "spigot", "bukkit", "purpur"]

    mc_version = str(env.get("MINECRAFT_VERSION") or "26.3").strip() or "26.3"
    return {
        "loader": loader,
        "project_type": project_type,
        "target_dir": target_dir,
        "compatible_loaders": compatible_loaders,
        "mc_version": mc_version,
        "is_minecraft": "minecraft" in egg_name or "java" in str(srv.get("startup_command") or "").lower(),
    }


def list_mc_versions() -> list[str]:
    """Fetch release Minecraft versions from Modrinth tags (cached 10 minutes)."""
    now = time.time()
    if _VERSION_CACHE["versions"] and (now - _VERSION_CACHE["ts"]) < 600:
        return list(_VERSION_CACHE["versions"])
    try:
        data = _http_get_json(f"{MODRINTH_API}/tag/game_version", timeout=6.0)
        releases = [v["version"] for v in data if v.get("version_type") == "release"]
        if "26.3" not in releases:
            releases.insert(0, "26.3")
        _VERSION_CACHE["ts"] = now
        _VERSION_CACHE["versions"] = releases[:40]
        return list(_VERSION_CACHE["versions"])
    except Exception:
        return ["26.3", "1.21.4", "1.21.3", "1.21.1", "1.20.4", "1.20.1", "1.19.4"]


def search_compatible_projects(
    query: str,
    loader: str,
    mc_version: str,
    limit: int = 18,
    offset: int = 0,
) -> dict[str, Any]:
    """Search Modrinth strictly filtered to compatible loader + Minecraft version."""
    clean_loader = "fabric" if loader == "fabric" else "paper"
    if clean_loader == "fabric":
        project_type = "mod"
        loader_facets = ["categories:fabric"]
    else:
        project_type = "plugin"
        loader_facets = ["categories:paper", "categories:spigot", "categories:bukkit", "categories:purpur"]

    facets: list[list[str]] = [
        [f"project_type:{project_type}"],
        loader_facets,
    ]
    if mc_version and mc_version.lower() != "any":
        facets.append([f"versions:{mc_version}"])

    params = urllib.parse.urlencode(
        {
            "query": query.strip(),
            "facets": json.dumps(facets),
            "limit": min(30, max(1, int(limit))),
            "offset": max(0, int(offset)),
            "index": "downloads",
        }
    )
    res = _http_get_json(f"{MODRINTH_API}/search?{params}")
    hits = []
    for item in res.get("hits", []):
        cats = item.get("categories") or []
        # Ensure strict server-side verification that at least one compatible loader category is present
        allowed_set = {"fabric"} if clean_loader == "fabric" else {"paper", "spigot", "bukkit", "purpur"}
        if cats and not (set(cats) & allowed_set):
            continue
        if mc_version and mc_version.lower() != "any":
            vers = item.get("versions") or []
            if vers and mc_version not in vers:
                continue
        hits.append(
            {
                "project_id": item.get("project_id"),
                "slug": item.get("slug"),
                "title": item.get("title"),
                "description": item.get("description"),
                "author": item.get("author"),
                "icon_url": item.get("icon_url"),
                "downloads": item.get("downloads", 0),
                "follows": item.get("follows", 0),
                "categories": cats,
                "project_type": item.get("project_type"),
                "versions": item.get("versions", [])[-8:],
            }
        )
    return {
        "hits": hits,
        "total_hits": res.get("total_hits", len(hits)),
        "loader": clean_loader,
        "mc_version": mc_version,
    }


def resolve_compatible_version(
    project_id: str,
    loader: str,
    mc_version: str,
) -> dict[str, Any]:
    """Fetch the newest Modrinth version strictly matching `loader` and `mc_version`."""
    loaders = ["fabric"] if loader == "fabric" else ["paper", "spigot", "bukkit", "purpur"]
    qs: dict[str, str] = {"loaders": json.dumps(loaders)}
    if mc_version and mc_version.lower() != "any":
        qs["game_versions"] = json.dumps([mc_version])
    url = f"{MODRINTH_API}/project/{urllib.parse.quote(project_id)}/version?{urllib.parse.urlencode(qs)}"
    versions = _http_get_json(url)
    if not versions:
        raise RuntimeError(
            f"No compatible {loader} release found for Minecraft {mc_version} on Modrinth."
        )
    chosen = versions[0]
    files = chosen.get("files") or []
    primary = next((f for f in files if f.get("primary")), files[0] if files else None)
    if not primary or not primary.get("url"):
        raise RuntimeError("Selected Modrinth version has no downloadable file.")
    return {
        "version_id": chosen.get("id"),
        "version_number": chosen.get("version_number"),
        "name": chosen.get("name"),
        "loaders": chosen.get("loaders", []),
        "game_versions": chosen.get("game_versions", []),
        "filename": primary["filename"],
        "url": primary["url"],
        "size": primary.get("size", 0),
    }


def resolve_server_jar_url(loader: str, mc_version: str) -> dict[str, str]:
    """Resolve official PaperMC or FabricMC server JAR download URL for `mc_version`."""
    clean_loader = "fabric" if loader == "fabric" else "paper"
    ver = mc_version.strip() or "26.3"

    if clean_loader == "paper":
        try:
            ver_data = _http_get_json(f"https://api.papermc.io/v2/projects/paper/versions/{urllib.parse.quote(ver)}")
        except RuntimeError as exc:
            proj = _http_get_json("https://api.papermc.io/v2/projects/paper")
            avail = proj.get("versions", [])[-6:]
            raise RuntimeError(
                f"PaperMC has no build for Minecraft '{ver}' yet (latest available: {', '.join(avail)}). "
                f"Change Minecraft Version in Startup or upload your custom server.jar."
            ) from exc
        builds = ver_data.get("builds") or []
        if not builds:
            raise RuntimeError(f"No PaperMC builds found for {ver}")
        latest_build = builds[-1]
        build_info = _http_get_json(
            f"https://api.papermc.io/v2/projects/paper/versions/{urllib.parse.quote(ver)}/builds/{latest_build}"
        )
        dl = build_info.get("downloads", {}).get("application", {})
        fname = dl.get("name") or f"paper-{ver}-{latest_build}.jar"
        url = (
            f"https://api.papermc.io/v2/projects/paper/versions/{urllib.parse.quote(ver)}"
            f"/builds/{latest_build}/downloads/{urllib.parse.quote(fname)}"
        )
        return {"url": url, "filename": "server.jar", "detail": f"Paper {ver} build #{latest_build}"}

    # Fabric server launcher JAR
    loaders = _http_get_json(f"https://meta.fabricmc.net/v2/versions/loader/{urllib.parse.quote(ver)}")
    if not loaders:
        raise RuntimeError(
            f"Fabric Meta has no loader for Minecraft '{ver}'. "
            f"Update Minecraft Version in Startup or upload your custom JAR."
        )
    loader_ver = loaders[0]["loader"]["version"]
    installers = _http_get_json("https://meta.fabricmc.net/v2/versions/installer")
    if not installers:
        raise RuntimeError("Could not fetch Fabric installer version.")
    inst_ver = installers[0]["version"]
    url = (
        f"https://meta.fabricmc.net/v2/versions/loader/{urllib.parse.quote(ver)}"
        f"/{urllib.parse.quote(loader_ver)}/{urllib.parse.quote(inst_ver)}/server/jar"
    )
    return {
        "url": url,
        "filename": "fabric-server-launch.jar",
        "detail": f"Fabric {ver} (loader {loader_ver}, installer {inst_ver})",
    }
