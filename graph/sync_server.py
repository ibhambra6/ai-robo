
import os, requests
from fastapi import FastAPI
from pydantic import BaseModel
from neo4j import GraphDatabase

app = FastAPI()

NEO4J_URI = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.environ.get("NEO4J_USER", "neo4j")
NEO4J_PASS = os.environ.get("NEO4J_PASS", "o_Lur4pr2NW5oD1Y2KlTKNOMMMSwKT4neYHFoXN8Pao")
SIM_URL = os.environ.get("SIM_URL", "http://localhost:8001")

driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASS))

class SyncReq(BaseModel):
    # Allow manual override of sim url per call, optional
    sim_url: str | None = None

def sync_scene_once(sim_url: str):
    scene = requests.get(f"{sim_url}/objects", timeout=5).json()
    with driver.session() as s:
        # Simple reset+rebuild for hack day
        s.execute_write(lambda tx: tx.run("MATCH (o:Object) DETACH DELETE o"))
        for o in scene:
            s.execute_write(lambda tx, o=o: tx.run(
                """
                MERGE (obj:Object {id: $id})
                SET obj.color = $color, obj.x = $x, obj.y = $y, obj.z = $z
                """, id=str(o["id"]), color=o["color"],
                x=o["position"][0], y=o["position"][1], z=o["position"][2]
            ))

@app.get("/healthz")
def healthz():
    return {"ok": True}

@app.post("/sync")
def sync(req: SyncReq):
    url = req.sim_url or SIM_URL
    sync_scene_once(url)
    return {"ok": True, "synced_from": url}
