from neo4j import GraphDatabase


def merge_lyric_labels(uri, user, password, target_label="Lyric", source_label="lyric"):
    driver = GraphDatabase.driver(uri, auth=(user, password))
    
    with driver.session() as session:

        session.run("""
MATCH (john:Person {name: 'Lyric'}), (tom:Person {name: 'lyric'})
WITH [john, tom] AS nodes
CALL apoc.refactor.mergeNodes(nodes, {
  properties: {
    name: 'overwrite'
  },
  mergeRels: true
})
YIELD node
RETURN node
        """)

    driver.close()
if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    import os
    merge_lyric_labels(
        uri=os.getenv("NEO4J_URI"),
        user=os.getenv("NEO4J_USERNAME"),
        password=os.getenv("NEO4J_PASSWORD")
    )