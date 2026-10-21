#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
python3 digital_product_launch/build_buyer_download.py
python3 digital_product_launch/validate_upload.py digital_product_launch/BUYER_DOWNLOAD.zip
python3 -m unittest discover -s tests -v
