COPY (WITH suspect as (select m from 'roi.parquet' where circ AND (h in (from 'multi.parquet') or k in (from 'multi.parquet'))),
keys AS (select m,bl,li,unnest([h,k]) id,unnest([1,2]) side_order from 'roi.parquet' semi join suspect using(m)),
ranked as (select m,id,row_number() over(partition by m order by min((bl,li,side_order))) oid from keys group by m,id)
select m market,list(oid) uncertain from ranked semi join 'multi.parquet' using(id) group by m) to 'ambiguous.parquet';
