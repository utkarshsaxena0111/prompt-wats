import os
os.environ.setdefault('MEDSUPPLY_RATE_LIMIT', '100000')  # tests post far faster than a human; rate limiting has its own test
