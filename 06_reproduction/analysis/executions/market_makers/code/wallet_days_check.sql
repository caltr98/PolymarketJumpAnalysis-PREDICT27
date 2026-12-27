-- Are both trades of every reversal marked as circular? Checked on the finished groups.
COPY (SELECT count(*) AS legs, count(e.ord) AS marked FROM (SELECT market, unnest([open_ord, close_ord]) AS ord FROM read_parquet('reversal_rows/*.parquet')) l
      LEFT JOIN read_parquet('execution_rows/*.parquet') e USING (market, ord)) TO '/dev/stdout' (HEADER);
