WITH orders AS (SELECT m,h AS id,a AS owner FROM 'signed.parquet' UNION ALL SELECT m,k,b FROM 'signed.parquet'),
audit AS (SELECT id,min(owner)<>max(owner) owners,min(m)<>max(m) markets, count(*)<>count(m) AND count(m)>0 AS mixed FROM orders GROUP BY id)
SELECT count(*), count_if(owners),count_if(markets),count_if(mixed) FROM audit
