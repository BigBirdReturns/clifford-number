#!/bin/bash
# Companies House free bulk products: the company register and the ownership (persons with significant control) snapshot.
# One connection at a time, resumable. Edition date as first argument (the files are reissued monthly / daily).
ED=${1:-2026-12-06}; TAG=${ED//-/}
cd "$(dirname "$0")" && mkdir -p raw/companies-house-basic-$TAG raw/companies-house-psc-$TAG && cd raw
B=https://download.companieshouse.gov.uk
curl -sS -f -C - --retry 5 --retry-delay 20 -A "west-map/1.0" -o companies-house-basic-$TAG/BasicCompanyDataAsOneFile-$ED.zip $B/BasicCompanyDataAsOneFile-$ED.zip && echo "register done $(date -u +%T)"
for i in $(seq 1 33); do
  f=psc-snapshot-${ED}_${i}of33.zip
  curl -sS -f -C - --retry 5 --retry-delay 20 -A "west-map/1.0" -o companies-house-psc-$TAG/$f $B/$f && echo "ownership $i done $(date -u +%T)" || echo "ownership $i FAILED"
done
echo ALL DONE
