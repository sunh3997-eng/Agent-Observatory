"""
Setuptools configuration for agent-observatory-sdk.

This file is retained for compatibility with tools that do not yet support
PEP 517/518 builds.  All canonical metadata lives in ``pyproject.toml``.
"""

from setuptools import find_packages, setup

setup(
    name="agent-observatory-sdk",
    version="0.1.0",
    description="Python SDK for the Agent Observatory AI observability platform.",
    long_description=open("README.md", encoding="utf-8").read()
    if __import__("os").path.exists("README.md")
    else "",
    long_description_content_type="text/markdown",
    author="Agent Observatory",
    author_email="sdk@observatory.example.com",
    url="https://github.com/agent-observatory/sdk-python",
    license="MIT",
    packages=find_packages(exclude=["tests*", "docs*"]),
    python_requires=">=3.9",
    install_requires=[
        "pydantic>=2.0",
        "httpx>=0.24",
        "colorama",
    ],
    extras_require={
        "langchain": [
            "langchain-core>=0.1.0",
        ],
        "dev": [
            "pytest>=7.0",
            "pytest-asyncio>=0.21",
            "pytest-cov>=4.0",
            "mypy>=1.0",
            "ruff>=0.1",
        ],
    },
    classifiers=[
        "Development Status :: 3 - Alpha",
        "Intended Audience :: Developers",
        "License :: OSI Approved :: MIT License",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Topic :: Software Development :: Libraries :: Python Modules",
        "Topic :: Scientific/Engineering :: Artificial Intelligence",
    ],
    keywords=["agent", "observability", "tracing", "llm", "langchain", "ai"],
)
