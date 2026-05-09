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
    merge_lyric_labels(
        uri="neo4j://localhost:7687",
        user="neo4j",
        password=os.getenv("NEO4J_PASSWORD")
    )