-- Initialize all 7 isolated logical databases for Shubhmanglam v1 (D-003).
SELECT 'CREATE DATABASE db_gateway' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'db_gateway')\gexec
SELECT 'CREATE DATABASE db_voice' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'db_voice')\gexec
SELECT 'CREATE DATABASE db_llm' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'db_llm')\gexec
SELECT 'CREATE DATABASE db_brain' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'db_brain')\gexec
SELECT 'CREATE DATABASE db_astrology' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'db_astrology')\gexec
SELECT 'CREATE DATABASE db_orders' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'db_orders')\gexec
SELECT 'CREATE DATABASE db_media' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'db_media')\gexec
