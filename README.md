# 🧪 Litmus: Agentic DataOps Framework

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Code Style: Black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

**Litmus** is a stateless, agentic CI/CD framework for Data Quality and Drift Detection. It integrates directly into your Git workflow to catch bad data and schema changes *before* they break downstream pipelines.

---

## 🚀 Key Features

*   **Stateless Architecture**: No database to manage. Configuration lives in your Git repo (`.litmus/`).
*   **GitOps Native**: Run checks on every PR. If schema drift is detected, Litmus **auto-heals** by proposing a Side-PR with updated configs.
*   **Agentic Config Generation**: Uses LLMs (Bedrock, Ollama) to automatically generate comprehensive Great Expectations and Evidently YAML configurations.
*   **Polyglot Support**: Integrate into any repository (Python, Node, Go, DBT) via our [GitHub Action](#-github-actions-integration).

---

## 📦 Installation

### Prerequisites
*   Python 3.11+
*   Snowflake Account

### Option 1: Install from PyPI (Recommended)
```bash
pip install litmus-ai
```

### Option 2: Install from Source
For the latest features:
```bash
pip install git+https://github.com/prakashkumar007/litmus-ai.git
```

### Option 2: For Contributors (Development)
If you want to modify Litmus or run the Streamlit agent locally:
```bash
git clone https://github.com/prakashkumar007/litmus-ai.git
cd litmus-ai
pip install -e .
```

### Option 3: GitHub Action (Zero Install)
You can use Litmus in your CI/CD pipelines without installing anything locally. See [GitHub Actions Integration](#-github-actions-integration).

---

## 🛠️ Configuration

### 1. The `litmus.yml` File
Create a `litmus.yml` file in the root of your repository. This manages connections and agent settings.

```yaml
snowflake:
  account: "${SNOWFLAKE_ACCOUNT}"
  user: "${SNOWFLAKE_USER}"
  warehouse: "COMPUTE_WH"
  database: "ANALYTICS"
  schema: "PUBLIC"

storage:
  type: "s3"
  bucket: "${LITMUS_REPORT_BUCKET}"  # Optional: For storing HTML reports

agent:
  provider: "bedrock" # or 'ollama'
```

### 2. Environment Variables
Set the following environment variables (locally or in GitHub Secrets):
*   `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_PASSWORD` (or `SNOWFLAKE_PRIVATE_KEY`)
*   `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` (if using Bedrock/S3)

---

## 🏃 Usage

### CLI Commands

**Generate Configuration (using LLM)**
```bash
litmus generate_config --table ORDERS
# Creates .litmus/ORDERS/quality.yaml and drift.yaml
```

**Run All Checks**
```bash
litmus run_project
# Scans .litmus/ directory and executes all defined checks
```

**Run Single Check**
```bash
litmus run_quality --config-file .litmus/ORDERS/quality.yaml --table-name ORDERS
```

### Streamlit Agent
Launch the interactive AI agent to inspect schemas and run checks via chat.
```bash
streamlit run src/litmus/streamlit_app.py
```

---

## 🤖 GitHub Actions Integration

Litmus is designed to run as a **GitHub Action**. Add this workflow to ` .github/workflows/litmus.yml`:

```yaml
name: Litmus DataOps

on: [pull_request]

jobs:
  data-quality:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      
      - name: Run Litmus Checks
        uses: prakashkumar007/litmus-ai@v1
        env:
          SNOWFLAKE_ACCOUNT: ${{ secrets.SNOWFLAKE_ACCOUNT }}
          SNOWFLAKE_USER: ${{ secrets.SNOWFLAKE_USER }}
          SNOWFLAKE_PASSWORD: ${{ secrets.SNOWFLAKE_PASSWORD }}
        with:
          args: "run_project"
```

### Auto-Healing Workflow
If a schema change breaks your checks, Litmus can automatically generate a fix. See [Auto-Healing Documentation](docs/auto_healing.md).

---

## 🏗️ Architecture

1.  **Inspector**: Reads Snowflake metadata.
2.  **Agent**: LLM generates `quality.yaml` (GX) and `drift.yaml` (Evidently).
3.  **Runner**: Executes checks using `litmus run_project`.
4.  **Reporter**: Uploads HTML reports to S3.

All state is managed via files in `.litmus/`.

---

## 🤝 Contributing

We welcome contributions! Please see [CONTRIBUTING.md](CONTRIBUTING.md) for details.

1.  Fork the repo
2.  Create your feature branch (`git checkout -b feature/amazing-feature`)
3.  Commit your changes (`git commit -m 'Add some amazing feature'`)
4.  Push to the branch (`git push origin feature/amazing-feature`)
5.  Open a Pull Request
