from fastapi import FastAPI

app = FastAPI(title="Real-Time Messaging Server")


@app.get("/")
def root():
    return {"status": "running", "message": "Messaging server is up"}