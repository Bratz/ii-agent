"""Skill dependency installer — executes install specs from SKILL.md frontmatter.

Ported from OpenClaw's skill install mechanism. When a skill fails eligibility
due to a missing binary, this module can attempt to install the required
dependency using the appropriate package manager.

Supported install kinds:
- ``brew`` — Homebrew (macOS/Linux)
- ``npm``/``node`` — Node.js packages (global)
- ``pip`` — Python packages
- ``apt`` — APT packages (Debian/Ubuntu)

Deferred (parsed but not executed):
- ``go`` — Go modules
- ``uv`` — uv packages
- ``download`` — Direct URL downloads
"""

from __future__ import annotations

import logging
import platform
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


@dataclass
class InstallResult:
    """Result of an installation attempt."""
    success: bool
    kind: str
    package: str
    output: str
    error: Optional[str] = None


def _has_binary(name: str) -> bool:
    """Check if a binary exists on PATH."""
    return shutil.which(name) is not None


def _run_install_command(
    cmd: List[str],
    timeout: int = 120,
) -> Tuple[bool, str]:
    """Run an install command and return (success, output)."""
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=(platform.system() == "Windows"),
        )
        output = result.stdout + result.stderr
        return result.returncode == 0, output.strip()
    except subprocess.TimeoutExpired:
        return False, f"Command timed out after {timeout}s: {' '.join(cmd)}"
    except FileNotFoundError:
        return False, f"Package manager not found: {cmd[0]}"
    except Exception as e:
        return False, f"Install error: {e}"


def install_dependency(spec: Dict[str, Any]) -> InstallResult:
    """Install a single dependency from an install spec.

    Args:
        spec: Install spec dict with ``kind``, ``formula``/``package``/``module``, etc.

    Returns:
        InstallResult with success status and output.
    """
    kind = spec.get("kind", "").lower()
    label = spec.get("label", "")

    if kind == "brew":
        formula = spec.get("formula", "")
        if not formula:
            return InstallResult(False, kind, "", "", "No formula specified")
        if not _has_binary("brew"):
            return InstallResult(False, kind, formula, "", "Homebrew not installed")
        ok, output = _run_install_command(["brew", "install", formula])
        return InstallResult(ok, kind, formula, output, None if ok else output)

    elif kind in ("node", "npm"):
        package = spec.get("package", "")
        if not package:
            return InstallResult(False, kind, "", "", "No package specified")
        npm_cmd = "npm" if _has_binary("npm") else None
        if not npm_cmd:
            return InstallResult(False, kind, package, "", "npm not installed")
        ok, output = _run_install_command([npm_cmd, "install", "-g", package])
        return InstallResult(ok, kind, package, output, None if ok else output)

    elif kind == "pip":
        package = spec.get("package", "")
        if not package:
            return InstallResult(False, kind, "", "", "No package specified")
        pip_cmd = "pip3" if _has_binary("pip3") else "pip"
        if not _has_binary(pip_cmd):
            return InstallResult(False, kind, package, "", "pip not installed")
        ok, output = _run_install_command([pip_cmd, "install", package])
        return InstallResult(ok, kind, package, output, None if ok else output)

    elif kind == "apt":
        package = spec.get("package", "") or spec.get("formula", "")
        if not package:
            return InstallResult(False, kind, "", "", "No package specified")
        if not _has_binary("apt-get"):
            return InstallResult(False, kind, package, "", "apt-get not available (not Debian/Ubuntu)")
        ok, output = _run_install_command(["sudo", "apt-get", "install", "-y", package])
        return InstallResult(ok, kind, package, output, None if ok else output)

    elif kind == "go":
        module = spec.get("module", "")
        if not module:
            return InstallResult(False, kind, "", "", "No module specified")
        if not _has_binary("go"):
            return InstallResult(False, kind, module, "", "go binary not found")
        ok, output = _run_install_command(["go", "install", f"{module}@latest"])
        return InstallResult(ok, kind, module, output, None if ok else output)

    elif kind == "uv":
        package = spec.get("package", "")
        if not package:
            return InstallResult(False, kind, "", "", "No package specified")
        # Try uv first, fall back to pip
        if _has_binary("uv"):
            ok, output = _run_install_command(["uv", "pip", "install", package])
        elif _has_binary("pip"):
            ok, output = _run_install_command(["pip", "install", package])
        else:
            return InstallResult(False, kind, package, "", "Neither uv nor pip found")
        return InstallResult(ok, kind, package, output, None if ok else output)

    elif kind == "download":
        url = spec.get("url", "")
        if not url:
            return InstallResult(False, kind, "", "", "No URL specified")
        import tempfile
        import urllib.request
        import zipfile
        import tarfile
        import os
        try:
            tmp_dir = tempfile.mkdtemp(prefix="skill_install_")
            filename = url.rsplit("/", 1)[-1] or "download"
            dest_path = os.path.join(tmp_dir, filename)
            urllib.request.urlretrieve(url, dest_path, timeout=120)

            # Auto-extract archives
            extract_dir = spec.get("extract", tmp_dir)
            strip = int(spec.get("strip_components", 0))
            if filename.endswith((".tar.gz", ".tgz")):
                with tarfile.open(dest_path, "r:gz") as tf:
                    tf.extractall(extract_dir)
            elif filename.endswith(".zip"):
                with zipfile.ZipFile(dest_path, "r") as zf:
                    zf.extractall(extract_dir)

            return InstallResult(True, kind, url, f"Downloaded to {dest_path}", None)
        except Exception as e:
            return InstallResult(False, kind, url, "", str(e))

    else:
        return InstallResult(False, kind, "", "", f"Unknown install kind: {kind}")


def install_skill_dependencies(
    skill_metadata: Dict[str, Any],
) -> List[InstallResult]:
    """Install all dependencies for a skill based on its metadata.

    Args:
        skill_metadata: The skill's ``metadata`` dict containing ``install`` specs
            and ``requires`` checks.

    Returns:
        List of InstallResult for each install attempt.
    """
    results: List[InstallResult] = []

    # Get install specs
    install_specs = skill_metadata.get("install") or []
    if not install_specs:
        return results

    # Get required binaries to check which need installing
    requires = skill_metadata.get("requires") or {}
    required_bins = set(requires.get("bins") or [])
    any_bins = set(requires.get("anyBins") or [])

    # Determine which binaries are missing
    missing_bins = {b for b in required_bins if not _has_binary(b)}

    # For anyBins, install if NONE of them are present
    if any_bins and not any(_has_binary(b) for b in any_bins):
        missing_bins.update(any_bins)

    if not missing_bins:
        logger.info("All required binaries already installed")
        return results

    logger.info("Missing binaries: %s", missing_bins)

    # Try each install spec
    for spec in install_specs:
        spec_bins = set(spec.get("bins") or [])

        # Only install if this spec provides a missing binary
        if spec_bins and not spec_bins.intersection(missing_bins):
            continue

        # OS filter
        spec_os = spec.get("os")
        if spec_os:
            current_os = {
                "Darwin": "darwin",
                "Linux": "linux",
                "Windows": "win32",
            }.get(platform.system(), platform.system().lower())
            if current_os not in spec_os:
                logger.debug(
                    "Skipping install spec '%s': OS %s not in %s",
                    spec.get("id", "?"), current_os, spec_os,
                )
                continue

        result = install_dependency(spec)
        results.append(result)

        if result.success:
            logger.info(
                "Installed %s via %s: %s",
                result.package, result.kind, result.output[:100],
            )
            # Remove installed bins from missing set
            missing_bins -= spec_bins
        else:
            logger.warning(
                "Failed to install %s via %s: %s",
                result.package, result.kind, result.error,
            )

    return results
