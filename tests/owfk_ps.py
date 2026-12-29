# SPDX-License-Identifier: Apache-2.0
"""The environment for a PowerShell started by a check or a test."""
import os


def powershell_env(tmp):
    """PowerShell makes folders such as AppData\\Roaming in the home it is given: give it one that goes with this run."""
    home = os.path.join(tmp, "powershell-home")
    local, roaming = os.path.join(home, "AppData", "Local"), os.path.join(home, "AppData", "Roaming")
    os.makedirs(local, exist_ok=True)
    os.makedirs(roaming, exist_ok=True)
    return dict(os.environ, HOME=home, USERPROFILE=home, APPDATA=roaming, LOCALAPPDATA=local)
