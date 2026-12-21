"""Главная точка входа приложения SpaceMonitor (python -m app.main <command>)."""

from __future__ import annotations

import sys

from app.cli.commands import run_cli


def main() -> int:
    """Запускает CLI SpaceMonitor и возвращает код завершения процесса."""
    return run_cli()


if __name__ == "__main__":
    sys.exit(main())
