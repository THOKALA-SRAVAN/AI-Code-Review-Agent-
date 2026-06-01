"""Health sub-router — extended readiness/liveness probes under /api/v1."""

from fastapi import APIRouter

router = APIRouter()

# Detailed per-service probes will be added here in a future step.
# The primary /health endpoint lives in app/main.py.
