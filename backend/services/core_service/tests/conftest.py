"""
User Charges' demo accounts, bills and bookings take some seconds to make and add money to the books. Only its own demo test asks for
them (UCH_DEMO=1); every other test starts without them. Its kinds of user, rates, parks and parking places are always there.
"""
import os

os.environ.setdefault("UCH_DEMO", "0")
