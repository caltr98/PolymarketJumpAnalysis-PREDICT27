// Read DuckDB query results row by row through its C interface.
#pragma once
#include "duckdb.h"
#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

struct Rows {
    std::vector<void*> columns;
    idx_t size;
    template <class T> T at(int column, idx_t row) const { return static_cast<T*>(columns[column])[row]; }
};

class Duck {
    duckdb_database database;
    duckdb_connection connection;

    static Rows columns_of(duckdb_data_chunk chunk) {
        Rows rows{{}, duckdb_data_chunk_get_size(chunk)};
        for (idx_t c = 0; c < duckdb_data_chunk_get_column_count(chunk); ++c)
            rows.columns.push_back(duckdb_vector_get_data(duckdb_data_chunk_get_vector(chunk, c)));
        return rows;
    }

    duckdb_result query(const std::string& sql) {
        duckdb_result result;
        if (duckdb_query(connection, sql.c_str(), &result) == DuckDBError)
            throw std::runtime_error(duckdb_result_error(&result));
        return result;
    }

public:
    Duck() {
        if (duckdb_open(nullptr, &database) == DuckDBError || duckdb_connect(database, &connection) == DuckDBError)
            throw std::runtime_error("Cannot open DuckDB");
        run("SET threads=4");
        run("SET memory_limit='8GB'");
    }

    void run(const std::string& sql) {
        duckdb_result result = query(sql);
        duckdb_destroy_result(&result);
    }

    // The queries below never return NULL, so validity masks are not read.
    template <class Visit> void each(const std::string& sql, Visit visit) {
        duckdb_result result = query(sql);
        while (duckdb_data_chunk chunk = duckdb_fetch_chunk(result)) {
            visit_chunk(columns_of(chunk), visit);
            duckdb_destroy_data_chunk(&chunk);
        }
        duckdb_destroy_result(&result);
    }

    template <class Visit> static void visit_chunk(const Rows& rows, Visit visit) {
        for (idx_t row = 0; row < rows.size; ++row) visit(rows, row);
    }
};

// The price before a move is the price of the market's previous non-empty slot.
const std::string PREVIOUS = "lag(price) OVER (PARTITION BY market ORDER BY t_close)";

// A market always falls in file market % 512, so a batch of files holds whole markets.
inline std::string files(const std::string& prefix, int first, int count) {
    std::string list;
    for (int n = first; n < first + count; ++n)
        list += (list.empty() ? "'" : ",'") + prefix + std::string(3 - std::to_string(n).size(), '0') + std::to_string(n) + ".parquet'";
    return "read_parquet([" + list + "])";
}
