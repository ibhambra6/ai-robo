
import os, requests
from neo4j import GraphDatabase

NEO4J_URI = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.environ.get("NEO4J_USER", "neo4j")
NEO4J_PASS = os.environ.get("NEO4J_PASS", "o_Lur4pr2NW5oD1Y2KlTKNOMMMSwKT4neYHFoXN8Pao")
SIM_URL = os.getenv("SIM_URL", "http://localhost:8001")

driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASS))

def sync_scene():
    scene = requests.get(f"{SIM_URL}/objects").json()
    with driver.session() as s:
        s.execute_write(lambda tx: tx.run("MATCH (o:Object) DETACH DELETE o"))
        for o in scene:
            s.execute_write(lambda tx, o=o: tx.run(
                """
                MERGE (obj:Object {id: $id})
                SET obj.color = $color, obj.x = $x, obj.y = $y, obj.z = $z
                """, id=str(o["id"]), color=o["color"], x=o["position"][0], y=o["position"][1], z=o["position"][2]
            ))

if __name__ == "__main__":
    sync_scene()
    print("Neo4j scene sync complete.")
