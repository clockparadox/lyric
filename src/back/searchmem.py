from neo4j import GraphDatabase
from neo4j_graphrag.retrievers import VectorRetriever
from neo4j_graphrag.llm import OpenAILLM
from neo4j_graphrag.generation import GraphRAG
#from neo4j_graphrag.embeddings import OpenAIEmbeddings
from neo4j_graphrag.embeddings import OllamaEmbeddings
import os
from dotenv import load_dotenv
from neo4j_graphrag.retrievers import VectorCypherRetriever
# 1. Neo4j driver
class Searchmem:
    def __init__(self):
        
        load_dotenv(".env")
        #MODEL_NAME = os.getenv("SEARCH_MODEL_NAME")
        NEO4J_URI = os.getenv("NEO4J_URI")
        NEO4J_USERNAME = os.getenv("NEO4J_USERNAME")
        NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD")
        EMBEDDER=os.getenv("EMBEDDER")
        # Connect to the Neo4j database
        self.driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USERNAME, NEO4J_PASSWORD))
        INDEX_NAME = "chunks"

        # Connect to Neo4j database
        #driver = GraphDatabase.driver(URI, auth=AUTH)

        # 2. Retriever
        # Create Embedder object, needed to convert the user question (text) to a vector
        #embedder = OpenAIEmbeddings(model="text-embedding-3-large")
        embedder = OllamaEmbeddings(model=EMBEDDER)
        # Initialize the retriever

        #retriever = VectorRetriever(driver, INDEX_NAME, embedder)
        self.retriever = VectorCypherRetriever(
            driver=self.driver,
            index_name=INDEX_NAME,
            embedder=embedder,
            retrieval_query="""
                WITH node AS chunk, score
                OPTIONAL MATCH (entity:__Entity__)-[:FROM_CHUNK]->(chunk)
                OPTIONAL MATCH (entity)-[r]-(connected:__Entity__)
                WITH chunk, entity, score,
                    collect(distinct {
                        entity_name: entity.name,
                        relationship: type(r),
                        connected_entity: connected.name
                    }) as relationships
                
                RETURN 
                    chunk.text as chunk_text,
                    entity.name as entity_name,
                    relationships as graph_relationships,
                    score
                ORDER BY score DESC
                LIMIT 5
            """
        )
    def query(self,text:str):
        # Query the graph
        #query_text = text
        retriever_result = self.retriever.search(query_text=text, top_k=5)
        return str(retriever_result)
        # response = self.rag.search(query_text=text, retriever_config={"top_k": 5})
        # return response.answer
    def close(self):
        self.driver.close()
class Searchmemstrict():
    def __init__(self):
        
        load_dotenv(".env")
        MODEL_NAME = os.getenv("SEARCH_MODEL_NAME")
        NEO4J_URI = os.getenv("NEO4J_URI")
        NEO4J_USERNAME = os.getenv("NEO4J_USERNAME")
        NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD")
        EMBEDDER=os.getenv("EMBEDDER")
        # Connect to the Neo4j database
        self.driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USERNAME, NEO4J_PASSWORD))
        INDEX_NAME = "chunks"

        # Connect to Neo4j database
        #driver = GraphDatabase.driver(URI, auth=AUTH)

        # 2. Retriever
        # Create Embedder object, needed to convert the user question (text) to a vector
        #embedder = OpenAIEmbeddings(model="text-embedding-3-large")
        embedder = OllamaEmbeddings(model=EMBEDDER)
        # Initialize the retriever

        #retriever = VectorRetriever(driver, INDEX_NAME, embedder)
        retriever = VectorCypherRetriever(
            driver=self.driver,
            index_name=INDEX_NAME,
            embedder=embedder,
            retrieval_query="""
                WITH node AS chunk, score
                OPTIONAL MATCH (entity:__Entity__)-[:FROM_CHUNK]->(chunk)
                OPTIONAL MATCH (entity)-[r]-(connected:__Entity__)
                WITH chunk, entity, score,
                    collect(distinct {
                        entity_name: entity.name,
                        relationship: type(r),
                        connected_entity: connected.name
                    }) as relationships
                
                RETURN 
                    chunk.text as chunk_text,
                    entity.name as entity_name,
                    relationships as graph_relationships,
                    score
                ORDER BY score DESC
                LIMIT 5
            """
        )
        llm = OpenAILLM(
            model_name=MODEL_NAME,
            model_params={
                "max_tokens": 2000,
                #"response_format": {"type": "json_object"},
                "temperature": 0,
            },
            base_url=os.getenv("SEARCH_BASE_URL"),
            api_key=os.getenv("SEARCH_API_KEY"),
        )
        # Initialize the RAG pipeline
        self.rag = GraphRAG(retriever=retriever, llm=llm)
    def query(self,text:str):
        # Query the graph
        #query_text = text
        #retriever_result = retriever.search(query_text=query_text, top_k=5)
        #print(retriever_result)
        response = self.rag.search(query_text=text, retriever_config={"top_k": 5})
        return response.answer
    def close(self):
        self.driver.close()