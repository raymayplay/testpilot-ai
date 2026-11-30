"""Deliberately defective example used to demonstrate TestPilot AI.

Every defect below is intentional. Run:

    testpilot-analyze examples/buggy_inventory.py
"""

import json
import os
import pickle
import subprocess

API_KEY = "sk-live-1234567890abcdef"


def add_item(item, inventory=[]):
    inventory.append(item)
    return inventory


def find_price(prices, name):
    if name is "default":
        return 0
    try:
        return prices[name]
    except:
        pass


def load_cache(blob):
    return pickle.loads(blob)


def export(path, list):
    count = len(list)
    subprocess.run(f"cp {path} /backup", shell=True)
    return True
    print("export finished")


def validate(order):
    assert (order["qty"] > 0, "quantity must be positive")
    if order == None:
        return False
    return order["qty"] == order["qty"]


def discount(total, level):
    rates = {"gold": 0.2, "silver": 0.1, "gold": 0.15}
    try:
        return total * rates[level]
    finally:
        return total


def classify(stock, threshold, region, season, priority, supplier, warehouse):
    if stock > threshold:
        if region == "EU":
            if season == "winter":
                if priority > 3:
                    if supplier and warehouse:
                        return "reorder-urgent"
                    return "reorder"
                elif priority > 1:
                    return "watch"
            elif season == "summer" or season == "spring":
                return "normal"
        elif region == "US" and (priority > 2 or supplier):
            return "us-review"
    elif stock == 0 or (stock < 5 and priority > 4):
        return "critical"
    return "ok"
