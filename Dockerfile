FROM python:3.12-slim
WORKDIR /app
COPY praetor.py posture.py /app/
COPY fixtures /app/fixtures
USER 65532:65532
ENTRYPOINT ["python","praetor.py"]
CMD ["review","fixtures/plan.json","fixtures/rates.json","--budget","100"]
