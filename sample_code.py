"""Sample module with intentional issues for testing the multi-model review."""

import os
import subprocess


def get_user_data(user_id):
    """Fetch user data from database."""
    query = f"SELECT * FROM users WHERE id = {user_id}"  # SQL injection
    return query


def run_command(cmd):
    """Run a shell command from user input."""
    result = subprocess.run(cmd, shell=True, capture_output=True)  # Command injection
    return result.stdout


def read_config():
    """Read config with hardcoded credentials."""
    db_password = "super_secret_123"  # Hardcoded secret
    return {
        "host": "localhost",
        "password": db_password,
    }


def process_items(items):
    """Process items with potential performance issue."""
    results = []
    for item in items:
        for other in items:  # O(n²) nested loop
            if item["id"] != other["id"]:
                results.append(compare(item, other))
    return results


def divide(a, b):
    """Divide two numbers."""
    return a / b  # No zero-division check
