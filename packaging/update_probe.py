"""Only for check_installed.py: starts the installer the way the packaged program does."""
import sys

from updates import start_installer

start_installer(sys.argv[1])
