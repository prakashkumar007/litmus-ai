# Contributing to Litmus

First off, thanks for taking the time to contribute! 🎉

Litmus is an **Agentic DataOps Framework** designed to make Data Quality and Drift Detection seamless and stateless. We welcome contributions from the community to make it even better.

## 🛠️ Development Setup

### Prerequisites
- **Python 3.11** or higher.
- **Git**.
- Access to a **Snowflake** account (for integration testing).

### Setting up your Environment

1.  **Fork** the repository on GitHub.
2.  **Clone** your fork locally:
    ```bash
    git clone https://github.com/YOUR_USERNAME/litmus-ai.git
    cd litmus-ai
    ```
3.  **Create a Virtual Environment**:
    ```bash
    python -m venv venv
    source venv/bin/activate  # On Windows: venv\Scripts\activate
    ```
4.  **Install Dependencies** (Editable Mode):
    ```bash
    pip install -e ".[dev]"
    # Or just
    pip install -e .
    ```

## 🧪 Running Tests

We prioritize high quality and stability. Please ensure your changes pass existing tests.

### 1. Unit Tests
*Currently, we are building out our test suite. If you add a feature, please add a corresponding test.*

```bash
# Run pytest (if configured)
pytest tests/
```

### 2. Manual Verification
You can verify your changes using the CLI locally:
```bash
# Generate config for a test table
litmus generate_config --table ORDERS

# Run checks
litmus run_project
```

## 💻 Coding Standards

To maintain a high-quality codebase, we follow these standards:

1.  **Statelessness**: Litmus does NOT write to databases (except for `LITMUS` metadata tables if strictly necessary, but preferably Git). **Do not add logic that stores run history in a database.**
2.  **Type Hints**: All function signatures must have Python type hints.
    ```python
    # Good
    def connect(user: str, retries: int = 3) -> Connection: ...
    ```
3.  **Docstrings**: Use Google-style docstrings for all modules, classes, and public functions.
4.  **Logging**: Use `structlog` (`logger`) instead of `print` statements.
5.  **Security**: Follow OWASP best practices. No secrets in logs. Sanitize inputs.

## 🚀 Pull Request Process

1.  Create a new branch for your feature or fix:
    ```bash
    git checkout -b feature/my-new-feature
    ```
2.  Commit your changes with clear, descriptive messages:
    ```bash
    git commit -m "feat(cli): add support for custom drift windows"
    ```
3.  Push to your fork and submit a **Pull Request**.
4.  Describe your changes in the PR description. Link to any related issues.

## 🐛 Reporting Bugs

If you find a bug, please create an issue on GitHub describing:
1.  Steps to reproduce.
2.  Expected behavior.
3.  Actual behavior.
4.  Context (OS, Python version, etc.).

## 📜 License

By contributing, you agree that your contributions will be licensed under the MIT License.
