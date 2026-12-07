#!/bin/bash
# Start an interactive Bluesky session for My Instrument.
# Usage: ./start_bluesky.sh

CONDA_ENV="myinst-bits"

# Activate conda.  Works even when conda is not on PATH (e.g. a tcsh login
# shell that never ran `conda init`): fall back to the known installations.
CONDA_BASE=$(conda info --base 2>/dev/null)
if [ -z "${CONDA_BASE}" ]; then
    for candidate in \
        /net/aquila/export/APSmaster/gateway/anaconda3/x86_64 \
        "${HOME}/anaconda3"; do
        if [ -f "${candidate}/etc/profile.d/conda.sh" ]; then
            CONDA_BASE="${candidate}"
            break
        fi
    done
fi
if [ -z "${CONDA_BASE}" ]; then
    echo "ERROR: conda not found. Make sure conda is initialized in your shell."
    exit 1
fi

source "${CONDA_BASE}/etc/profile.d/conda.sh"
conda activate "${CONDA_ENV}"

if [ "${CONDA_DEFAULT_ENV}" != "${CONDA_ENV}" ]; then
    echo "ERROR: failed to activate conda environment '${CONDA_ENV}'."
    exit 1
fi

echo "Starting Bluesky session for My Instrument (env: ${CONDA_ENV}) ..."
ipython -i -c "from my_instrument.startup import *"
