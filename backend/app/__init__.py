"""Intelligent Vehicle Rental System - backend package."""
import os
import warnings

# joblib (used by scikit-learn) tries to count CPU cores with the `wmic` tool, which
# newer Windows versions no longer ship. The warning is harmless. Setting the count to
# half the logical cores (the usual number of physical cores) skips that probe.
os.environ.setdefault("LOKY_MAX_CPU_COUNT", str(max(1, (os.cpu_count() or 2) // 2)))
warnings.filterwarnings("ignore", message="Could not find the number of physical cores")
