FROM grafana/k6:0.49.0
COPY workload.js /workload.js
ENTRYPOINT ["k6"]
CMD ["run", "/workload.js"]
