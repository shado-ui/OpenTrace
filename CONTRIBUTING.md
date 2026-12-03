# Contributing to OpenTrace

Thank you for considering a contribution.

## Before opening a change

1. Check existing issues and pull requests to avoid duplicate work.
2. For a substantial change, open an issue first to discuss the proposed behavior.
3. Keep changes focused and explain the user-facing impact.

## Development setup

OpenTrace targets Windows and uses Python with PySide6 and psutil.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

Run the checks used by CI:

```powershell
ruff check .
ruff format --check .
python -m compileall opentrace scripts tests
python -m unittest discover -s tests -v
```

## Pull requests

- Describe the problem and the proposed solution.
- Include steps to reproduce and verify behavioral changes.
- Add or update tests when changing logic.
- Update documentation and screenshots when the UI changes.
- Do not commit personal data, machine-specific output, API keys, or generated build artifacts.
- Keep Windows-specific behavior explicit and handle unavailable system features gracefully.

## Code quality

Prefer small, testable modules, clear error handling, and safe defaults. Diagnostic and optimization features must explain what they change and avoid making irreversible system changes without clear user confirmation.
