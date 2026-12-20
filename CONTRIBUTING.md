# Contributing

Contributions are welcome! Whether it's a bug fix, better title/DOI heuristics, or documentation improvements, thank you for helping researchers save time.

## Getting started

1. Fork the repository and clone your fork.
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Run the test suite to make sure everything passes:
   ```bash
   python -m unittest discover -s tests -v
   ```

## Submitting a pull request

- Keep changes focused and add or update unit tests in `tests/test_rename_articles.py` for any new behavior or bug fixes.
- Make sure all tests pass before opening a pull request.
- By contributing, you agree that your contributions will be licensed under the [MIT License](LICENSE).
