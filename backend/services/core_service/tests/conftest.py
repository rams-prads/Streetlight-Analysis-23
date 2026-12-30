"""
The demo work of User Charges, Town Planning and Stores takes some seconds to make, adds money to the books and leaves cases open. Only their own demo tests ask
for it (UCH_DEMO=1, TPL_DEMO=1, INV_DEMO=1); every other test starts without it. Kinds of user, rates, the plan and its rules are always there.
"""
import os

os.environ.setdefault("UCH_DEMO", "0")
os.environ.setdefault("TPL_DEMO", "0")
os.environ.setdefault("INV_DEMO", "0")
