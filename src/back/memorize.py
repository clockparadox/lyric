import asyncio
from neo4j import GraphDatabase
from neo4j_graphrag.embeddings import OllamaEmbeddings
from neo4j_graphrag.experimental.pipeline.kg_builder import SimpleKGPipeline
from neo4j_graphrag.llm import OpenAILLM
from dotenv import load_dotenv
import os
from pathlib import Path

load_dotenv(".env")
NEO4J_URI = os.getenv("NEO4J_URI")
NEO4J_USERNAME = os.getenv("NEO4J_USERNAME")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD")
USERNAME = os.getenv("USERNAME")
ASSISTANT_NAME = os.getenv("ASSISTANT_NAME")
class Memorize:

    async def create(self, file1: Path):
        driver = None
        try:
            driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USERNAME, NEO4J_PASSWORD))
            
            node_types = [
                "Person",
                "CoreTrait",           # 核心特质：稳定的内在倾向
                "BehaviorPattern",     # 行为模式：可观察的惯常行为
                "Drive",               # 驱动力：深层动机或渴望
                "TensionPoint",        # 张力点：内在矛盾或两难
                "CopingMechanism",     # 应对机制：面对特定情境的策略
                "ValueAnchor",         # 价值锚点：明确认同或不认同的事物
                "StateMarker",         # 状态标识：情境依赖的临时状态
                "VisionProjection",    # 愿景投射：对未来或理想的想象
                "Event",
                "Preference",           # 偏好：个人选择或决策
                "MyEmotion",             # 情感：个人状态或情感表达
                "Year",                # 时间点：事件发生的年份
                "Month_Year",               # 时间点：事件发生的月份
                "Day-Month-Year",                 # 时间点：事件发生的日期
            ]

            relationship_types = [
                "HAS_TRAIT",           # Person → CoreTrait
                "EXHIBITS",            # Person → BehaviorPattern
                "DRIVEN_BY",           # Person → Drive
                "HAS_TENSION",         # Person → TensionPoint
                "USES",                # Person → CopingMechanism
                "HOLDS",               # Person → ValueAnchor
                "IN_STATE",            # Person → StateMarker
                "ENVISIONS",            # Person → VisionProjection
                "EXPERIENCES",         # Person → Event
                "DISLIKES",            # Person → Preference
                "LIKES",               # Person → Preference
                "WHEN",      # Emotion → Event
                "FRIEND_OF",           # Person → Person
                "RELATED_TO",          # Person → Person
                "HAPPENS_ON",           
                "BELONGS_TO",  
                "IS"         
            ]

            patterns = [
                ("Person", "IS", "Person"),
                ("Person", "HAS_TRAIT", "CoreTrait"),
                ("Person", "EXHIBITS", "BehaviorPattern"),
                ("Person", "DRIVEN_BY", "Drive"),
                ("Person", "HAS_TENSION", "TensionPoint"),
                ("Person", "USES", "CopingMechanism"),
                ("Person", "HOLDS", "ValueAnchor"),
                ("Person", "IN_STATE", "StateMarker"),
                ("Person", "ENVISIONS", "VisionProjection"),
                ("Person", "EXPERIENCES", "Event"),
                ("Person", "DISLIKES", "Preference"),
                ("Person", "LIKES", "Preference"),
                ("MyEmotion", "WHEN", "Event"),
                ("Person", "FRIEND_OF", "Person"),
                ("Person", "RELATED_TO", "Person"),
                ("Event", "HAPPENS_ON", "Day-Month-Year"),
                ("Day-Month-Year", "BELONGS_TO", "Month_Year"),
                ("Month_Year", "BELONGS_TO", "Year"),
            ]
            
            embedder = OllamaEmbeddings(model=os.getenv("EMBEDDER"))

            llm = OpenAILLM(
                model_name=os.getenv("MEM_MODEL_NAME"),
                model_params={
                    "max_tokens": 20000,
                    "response_format": {"type": "json_object"},
                    "temperature": 0,
                },
                base_url=os.getenv("MEM_BASE_URL"),
                api_key=os.getenv("MEM_API_KEY"),
            )

            kg_builder = SimpleKGPipeline(
                llm=llm,
                driver=driver,
                embedder=embedder,
                schema="FREE",
                on_error="IGNORE",
                from_pdf=False,
            )

            with open(file1, "r", encoding='utf-8') as f:
                text = f.read()
                text = text.replace("user", USERNAME)
                text = text.replace("assistant", ASSISTANT_NAME)
                text += (
                    "\n\n【时间提取要求】请同时提取事件时间，建立关系链：\n"
                    "(Event)-[:HAPPENS_ON]->(Day-Month-Year)-[:BELONGS_TO]->(Month_Year)-[:BELONGS_TO]->(Year)"
                )

            await kg_builder.run_async(text=text)
            return {"status": "success"}
        except KeyboardInterrupt:
            pass
        except Exception as e:
            return {"status": "error", "message": str(e)}
        finally:
            if driver:
                driver.close()
    async def create_from_str(self, text: str):
        driver = None
        try:
            text = text.replace("user", USERNAME)
            text = text.replace("assistant", ASSISTANT_NAME)

            # Instruct FREE-schema LLM to extract time hierarchy
            time_instruction = (
                "\n\n【时间提取要求】请从以上对话中提取事件发生的时间，并建立以下关系链：\n"
                "(Event)-[:HAPPENS_ON]->(Day-Month-Year)-[:BELONGS_TO]->(Month_Year)-[:BELONGS_TO]->(Year)\n"
                "Day-Month-Year格式如'2026-05-22', Month_Year格式如'2026-05', Year格式如'2026'。\n"
                "每个事件都必须关联到具体日期。"
            )
            text = text + time_instruction
            driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USERNAME, NEO4J_PASSWORD),encrypted=False)
            
            node_types = [
                "Person",              # 核心实体
                "CoreTrait",           # 核心特质
                "BehaviorPattern",     # 行为模式：可观察的惯常行为
                "Drive",               # 驱动力：深层动机或渴望
                "TensionPoint",        # 张力点：内在矛盾或两难
                "CopingMechanism",     # 应对机制：面对特定情境的策略
                "ValueAnchor",         # 价值锚点：明确认同或不认同的事物
                "StateMarker",         # 状态标识：情境依赖的临时状态
                "VisionProjection",    # 愿景投射：对未来或理想的想象
                "Event",
                "Preference",           # 偏好：个人选择或决策
                "MyEmotion",             # 情感：个人状态或情感表达
                "Year",                # 时间点：事件发生的年份
                "Month_Year",               # 时间点：事件发生的月份
                "Day-Month-Year",                 # 时间点：事件发生的日期
            ]

            relationship_types = [
                "HAS_TRAIT",           # Person → CoreTrait
                "EXHIBITS",            # Person → BehaviorPattern
                "DRIVEN_BY",           # Person → Drive
                "HAS_TENSION",         # Person → TensionPoint
                "USES",                # Person → CopingMechanism
                "HOLDS",               # Person → ValueAnchor
                "IN_STATE",            # Person → StateMarker
                "ENVISIONS",            # Person → VisionProjection
                "EXPERIENCES",         # Person → Event
                "DISLIKES",            # Person → Preference
                "LIKES",               # Person → Preference
                "WHEN",      # Emotion → Event
                "FRIEND_OF",           # Person → Person
                "RELATED_TO",          # Person → Person
                "HAPPENS_ON",           
                "BELONGS_TO",  
                "IS"         
            ]

            patterns = [
                ("Person", "IS", "Person"),
                ("Person", "HAS_TRAIT", "CoreTrait"),
                ("Person", "EXHIBITS", "BehaviorPattern"),
                ("Person", "DRIVEN_BY", "Drive"),
                ("Person", "HAS_TENSION", "TensionPoint"),
                ("Person", "USES", "CopingMechanism"),
                ("Person", "HOLDS", "ValueAnchor"),
                ("Person", "IN_STATE", "StateMarker"),
                ("Person", "ENVISIONS", "VisionProjection"),
                ("Person", "EXPERIENCES", "Event"),
                ("Person", "DISLIKES", "Preference"),
                ("Person", "LIKES", "Preference"),
                ("MyEmotion", "WHEN", "Event"),
                ("Person", "FRIEND_OF", "Person"),
                ("Person", "RELATED_TO", "Person"),
                ("Event", "HAPPENS_ON", "Day-Month-Year"),
                ("Day-Month-Year", "BELONGS_TO", "Month_Year"),
                ("Month_Year", "BELONGS_TO", "Year"),
            ]
            
            embedder = OllamaEmbeddings(model=os.getenv("EMBEDDER"))

            llm = OpenAILLM(
                model_name=os.getenv("MEM_MODEL_NAME"),
                model_params={
                    "max_tokens": 20000,
                    "response_format": {"type": "json_object"},
                    "temperature": 0,
                    "extra_body": {
                        "chat_template_kwargs": {"enable_thinking": False}
                    },
                },
                base_url=os.getenv("MEM_BASE_URL"),
                api_key=os.getenv("MEM_API_KEY"),
                timeout=1200, 
            )

            kg_builder = SimpleKGPipeline(
                llm=llm,
                driver=driver,
                embedder=embedder,
                schema="FREE",
                on_error="IGNORE",
                from_pdf=False,
            )
            await kg_builder.run_async(text=text)
            with driver.session() as session:
                session.run("""
                    MATCH (a:Person {name: 'Lyric'}), (b:Person {name: 'lyric'})
                    WITH [a, b] AS nodes
                    CALL apoc.refactor.mergeNodes(nodes, {
                    properties: {
                        name: 'overwrite'
                    },
                    mergeRels: true
                    })
                    YIELD node
                    RETURN node
                """)
            return {"status": "success"}
        except KeyboardInterrupt:
            pass
        except Exception as e:
            return {"status": "error", "message": str(e)}
        finally:
            if driver:
                driver.close()
if __name__ == "__main__":
    asyncio.run(Memorize().create_from_str("我喜欢吃苹果"))