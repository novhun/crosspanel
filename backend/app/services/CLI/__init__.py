"""
CrossPanel Command Line Interface (csp)
=======================================
Unified multi-OS CLI for controlling all CrossPanel services, Docker containers,
databases, deployments, network tunnels, firewall rules, FTP, files, and system telemetry.
"""

from .installer import get_cli_bin_dirs, install_cli_global

__all__ = ["get_cli_bin_dirs", "install_cli_global"]
