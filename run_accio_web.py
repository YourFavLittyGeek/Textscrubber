"""Entry point of the separate "Accio Web.exe" (local browser interface). The desktop Accio.exe is run_accio.py."""
import multiprocessing
import sys

from accio.web.launcher import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
