"""Writes a small synthetic invoice file with 40 planted total errors, for build smoke tests."""
import csv
import random
import sys

random.seed(1)
with open(sys.argv[1], "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["id", "qty", "price", "subtotal", "tax", "total"])
    for i in range(20000):
        q, p = random.randint(1, 9), round(random.uniform(1, 300), 2)
        s = round(q * p, 2)
        t = round(s * 0.11, 2)
        w.writerow([i, q, p, s, t, round(s + t + (5 if i % 500 == 0 else 0), 2)])
