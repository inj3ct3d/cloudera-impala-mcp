import os

# Use the sqlite mock (alice: sales only, bob: sales + hr) for all tests.
os.environ.setdefault("IMPALA_BACKEND", "mock")
os.environ.setdefault("GATEWAY_SHARED_SECRET", "test-secret")
