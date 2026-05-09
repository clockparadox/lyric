from neo4j_graphrag.embeddings import OllamaEmbeddings
import os
from dotenv import load_dotenv
load_dotenv()
embedder = OllamaEmbeddings(model=os.getenv("EMBEDDER"))
test_embedding = embedder.embed_query("test")
print(f"模型维度: {len(test_embedding)}")