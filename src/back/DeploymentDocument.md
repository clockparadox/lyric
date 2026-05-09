安装Redis
npm install electron --save-dev
```
redis-cli
config set requirepass lyric
```
安装neo4j服务
https://github.com/neo4j-contrib/neo4j-apoc-procedures/releases/download/5.14.0/apoc-5.14.0-all.jar
将apoc-5.14.0-all.jar复制到neo4j的plugins目录下
重启neo4j服务
运行embedding_dimensions.py查看embedding维度
```
CREATE VECTOR INDEX chunks IF NOT EXISTS
FOR (n:Chunk) ON (n.embedding)
OPTIONS {indexConfig: {
  `vector.dimensions`: 4096,
  `vector.similarity_function`: 'cosine'
}}
```
vector.dimensions填上面运行得到的维度
