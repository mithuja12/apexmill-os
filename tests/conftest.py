"""Tests use the demo setup, never a real factory's database."""
import os

os.environ["DEMO_LOGINS"] = "on"
os.environ["APEXMILL_DB"] = ""
