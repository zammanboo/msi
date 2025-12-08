# term: powerUsage | utilization

python opensearch_to_csv.py \
  --url "http://opensearch.prod.gpuaas.com:30080" \
  --index "gpuaas-monitoring*" \
  --start-time "2025-12-01T00:00:00" \
  --end-time "2025-12-01T23:59:59" \
  --output gpu-power.csv \
  --term powerUsage
