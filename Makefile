.PHONY: install test lint agent cli

install:
	pip3 install -e ".[dev]"

test:
	pytest tests/

lint:
	ruff check src
	mypy src

agent:
	@if [ -f ./venv/bin/streamlit ]; then \
		./venv/bin/streamlit run src/litmus/streamlit_app.py; \
	else \
		streamlit run src/litmus/streamlit_app.py; \
	fi

setup:
	@if [ -f ./venv/bin/litmus ]; then \
		./venv/bin/litmus setup; \
	else \
		litmus setup; \
	fi


clean:
	rm -rf build dist .pytest_cache .mypy_cache
	find . -type d -name "__pycache__" -exec rm -rf {} +
