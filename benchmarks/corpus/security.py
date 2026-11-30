"""Security smells."""

import os
import pickle
import subprocess

import yaml

API_TOKEN = "ghp_live_9f8e7d6c5b4a3210"  # expect: TP306
DB_PASSWORD = "Sup3r-Secret!"  # expect: TP306


def run(cmd):
    return subprocess.run(cmd, shell=True, check=True)  # expect: TP303


def legacy(cmd):
    os.system(cmd)  # expect: TP304


def calc(expr):
    return eval(expr)  # expect: TP301


def dynamic(code):
    exec(code)  # expect: TP302


def restore(blob):
    return pickle.loads(blob)  # expect: TP305


def config(text):
    return yaml.load(text)  # expect: TP305


def connect(client):
    return client.login(user="admin", password="admin123")  # expect: TP306


# ----------------------------- clean near-misses ----------------------------- #
PASSWORD_FIELD = "password"
TOKEN = "token"
API_KEY = os.environ.get("API_KEY", "")
SECRET_PLACEHOLDER_TOKEN = "<your-token-here>"
DEFAULT_AUTH_TOKEN = "${AUTH_TOKEN}"


def ok_run(args):
    return subprocess.run(args, check=True)


def ok_yaml(text):
    return yaml.safe_load(text)


def ok_yaml_loader(text):
    return yaml.load(text, Loader=yaml.SafeLoader)


def ok_compare_label(field_name):
    return field_name == "password"
