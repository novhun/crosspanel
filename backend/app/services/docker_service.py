import os
import json
import yaml
import asyncio
import shutil
from typing import Dict, Any, List, Optional
from app.core.config import settings

class DockerService:
    TEMPLATES = {
        "wordpress": {
            "name": "WordPress + MariaDB",
            "category": "CMS & Web",
            "description": "Full WordPress blog and site engine paired with MariaDB database.",
            "default_port": 8080,
            "default_env": {
                "WORDPRESS_DB_PASSWORD": "crosspanel_db_pass",
                "WORDPRESS_DB_USER": "crosspanel_user",
                "WORDPRESS_DB_NAME": "wordpress"
            },
            "compose": """version: '3.8'
services:
  db:
    image: mariadb:10.11
    container_name: {app_name}_db
    restart: always
    environment:
      MYSQL_ROOT_PASSWORD: {WORDPRESS_DB_PASSWORD}
      MYSQL_DATABASE: {WORDPRESS_DB_NAME}
      MYSQL_USER: {WORDPRESS_DB_USER}
      MYSQL_PASSWORD: {WORDPRESS_DB_PASSWORD}
    volumes:
      - {app_name}_db_data:/var/lib/mysql

  wordpress:
    image: wordpress:latest
    container_name: {app_name}_app
    depends_on:
      - db
    restart: always
    ports:
      - "{port}:80"
    environment:
      WORDPRESS_DB_HOST: db:3306
      WORDPRESS_DB_USER: {WORDPRESS_DB_USER}
      WORDPRESS_DB_PASSWORD: {WORDPRESS_DB_PASSWORD}
      WORDPRESS_DB_NAME: {WORDPRESS_DB_NAME}
    volumes:
      - {app_name}_wp_data:/var/www/html

volumes:
  {app_name}_db_data:
  {app_name}_wp_data:
"""
        },
        "fastapi": {
            "name": "FastAPI (Python)",
            "category": "Backend API",
            "description": "High-performance Python ASGI API with auto OpenAPI docs and Uvicorn.",
            "default_port": 8000,
            "default_env": {
                "ENVIRONMENT": "production",
                "WORKERS": "2"
            },
            "compose": """version: '3.8'
services:
  api:
    image: tiangolo/uvicorn-gunicorn-fastapi:python3.11-slim
    container_name: {app_name}_api
    restart: always
    ports:
      - "{port}:80"
    environment:
      ENVIRONMENT: {ENVIRONMENT}
"""
        },
        "nodejs": {
            "name": "Node.js App",
            "category": "Backend / Fullstack",
            "description": "Modern Node.js runtime environment for microservices and backends.",
            "default_port": 3000,
            "default_env": {
                "NODE_ENV": "production",
                "PORT": "3000"
            },
            "compose": """version: '3.8'
services:
  app:
    image: node:20-alpine
    container_name: {app_name}_app
    restart: always
    ports:
      - "{port}:3000"
    command: node -e "const http=require('http');http.createServer((req,res)=>res.end('Hello from CrossPanel Node.js App!')).listen(3000,()=>console.log('Running on port 3000'))"
"""
        },
        "react": {
            "name": "React Single Page App",
            "category": "Frontend",
            "description": "Lightning fast React SPA served through high-performance Nginx web server.",
            "default_port": 5173,
            "default_env": {
                "VITE_API_URL": "http://localhost:8000"
            },
            "compose": """version: '3.8'
services:
  web:
    image: nginx:alpine
    container_name: {app_name}_web
    restart: always
    ports:
      - "{port}:80"
"""
        },
        "laravel": {
            "name": "Laravel PHP Framework",
            "category": "Web Framework",
            "description": "PHP web application framework with elegant, expressive syntax.",
            "default_port": 8001,
            "default_env": {
                "APP_ENV": "production",
                "APP_DEBUG": "false"
            },
            "compose": """version: '3.8'
services:
  laravel:
    image: bitnami/laravel:latest
    container_name: {app_name}_laravel
    restart: always
    ports:
      - "{port}:8000"
"""
        },
        "postgres": {
            "name": "PostgreSQL Database",
            "category": "Database",
            "description": "Powerful, open source object-relational database system.",
            "default_port": 5432,
            "default_env": {
                "POSTGRES_USER": "crosspanel",
                "POSTGRES_PASSWORD": "secure_db_password",
                "POSTGRES_DB": "crosspanel_db"
            },
            "compose": """version: '3.8'
services:
  postgres:
    image: postgres:16-alpine
    container_name: {app_name}_pg
    restart: always
    ports:
      - "{port}:5432"
    environment:
      POSTGRES_USER: {POSTGRES_USER}
      POSTGRES_PASSWORD: {POSTGRES_PASSWORD}
      POSTGRES_DB: {POSTGRES_DB}
    volumes:
      - {app_name}_pg_data:/var/lib/postgresql/data

volumes:
  {app_name}_pg_data:
"""
        },
        "django": {
            "name": "Django Web Application",
            "category": "Fullstack Framework",
            "description": "Batteries-included Python web framework for clean, rapid development.",
            "default_port": 8002,
            "default_env": {
                "DJANGO_SETTINGS_MODULE": "myproject.settings",
                "DEBUG": "0"
            },
            "compose": """version: '3.8'
services:
  django:
    image: python:3.11-slim
    container_name: {app_name}_django
    restart: always
    ports:
      - "{port}:8000"
    command: python -m http.server 8000
"""
        },
        "express": {
            "name": "Express.js REST API",
            "category": "Backend API",
            "description": "Fast, unopinionated, minimalist web framework for Node.js.",
            "default_port": 4000,
            "default_env": {
                "NODE_ENV": "production"
            },
            "compose": """version: '3.8'
services:
  express:
    image: node:20-alpine
    container_name: {app_name}_express
    restart: always
    ports:
      - "{port}:4000"
    command: node -e "const http=require('http');http.createServer((req,res)=>res.end(JSON.stringify({status:'ok',panel:'CrossPanel'}))).listen(4000)"
"""
        },
        "phpmyadmin": {
            "name": "phpMyAdmin (Auto Password-Free)",
            "category": "Database Management",
            "description": "Password-free, 1-click web database administration tool for MySQL and MariaDB.",
            "default_port": 888,
            "default_env": {
                "PMA_ARBITRARY": "1",
                "PMA_HOST": "host.docker.internal",
                "UPLOAD_LIMIT": "256M"
            },
            "compose": """version: '3.8'
services:
  phpmyadmin:
    image: phpmyadmin/phpmyadmin:latest
    container_name: {app_name}_phpmyadmin
    restart: always
    ports:
      - "{port}:80"
    environment:
      PMA_ARBITRARY: 1
      PMA_HOST: host.docker.internal
      UPLOAD_LIMIT: 256M
      PMA_USER: root
      PMA_PASSWORD: ""
"""
        },
        "nextjs": {
            "name": "Next.js App",
            "category": "Fullstack Framework",
            "description": "Production React framework with server rendering and API routes.",
            "default_port": 3001,
            "default_env": {"NODE_ENV": "production"},
            "compose": """version: '3.8'
services:
  web:
    image: node:20-alpine
    container_name: {app_name}_nextjs
    restart: always
    ports:
      - "{port}:3000"
    command: node -e "const http=require('http');http.createServer((req,res)=>res.end('CrossPanel Next.js Runtime Ready')).listen(3000)"
"""
        },
        "vuejs": {
            "name": "Vue.js Frontend",
            "category": "Frontend",
            "description": "Progressive JavaScript SPA served by Nginx.",
            "default_port": 5174,
            "default_env": {},
            "compose": """version: '3.8'
services:
  web:
    image: nginx:alpine
    container_name: {app_name}_vue
    restart: always
    ports:
      - "{port}:80"
"""
        },
        "mysql": {
            "name": "MySQL Database",
            "category": "Database",
            "description": "Popular relational database management system.",
            "default_port": 3306,
            "default_env": {"MYSQL_ROOT_PASSWORD": "crosspanel_root_pass", "MYSQL_DATABASE": "app_db"},
            "compose": """version: '3.8'
services:
  mysql:
    image: mysql:8.4
    container_name: {app_name}_mysql
    restart: always
    ports:
      - "{port}:3306"
    environment:
      MYSQL_ROOT_PASSWORD: {MYSQL_ROOT_PASSWORD}
      MYSQL_DATABASE: {MYSQL_DATABASE}
    volumes:
      - {app_name}_mysql_data:/var/lib/mysql

volumes:
  {app_name}_mysql_data:
"""
        },
        "redis": {
            "name": "Redis Cache",
            "category": "Database",
            "description": "In-memory data structure store and cache.",
            "default_port": 6379,
            "default_env": {},
            "compose": """version: '3.8'
services:
  redis:
    image: redis:7-alpine
    container_name: {app_name}_redis
    restart: always
    ports:
      - "{port}:6379"
"""
        },
        "mongodb": {
            "name": "MongoDB NoSQL",
            "category": "Database",
            "description": "Document-oriented NoSQL database.",
            "default_port": 27017,
            "default_env": {},
            "compose": """version: '3.8'
services:
  mongo:
    image: mongo:7
    container_name: {app_name}_mongo
    restart: always
    ports:
      - "{port}:27017"
    volumes:
      - {app_name}_mongo_data:/data/db

volumes:
  {app_name}_mongo_data:
"""
        },
        "nginx": {
            "name": "Nginx Reverse Proxy",
            "category": "Web Server",
            "description": "High-performance HTTP server and reverse proxy.",
            "default_port": 8085,
            "default_env": {},
            "compose": """version: '3.8'
services:
  nginx:
    image: nginx:alpine
    container_name: {app_name}_nginx
    restart: always
    ports:
      - "{port}:80"
"""
        },
        "php-fpm": {
            "name": "PHP-FPM Runtime",
            "category": "Runtime",
            "description": "FastCGI Process Manager for PHP workloads.",
            "default_port": 9000,
            "default_env": {},
            "compose": """version: '3.8'
services:
  php:
    image: php:8.3-fpm-alpine
    container_name: {app_name}_php
    restart: always
    ports:
      - "{port}:9000"
"""
        },
        "tailwind": {
            "name": "Tailwind CSS Builder",
            "category": "Frontend",
            "description": "Node.js workspace preconfigured for Tailwind CSS.",
            "default_port": 5175,
            "default_env": {},
            "compose": """version: '3.8'
services:
  tailwind:
    image: node:20-alpine
    container_name: {app_name}_tailwind
    restart: always
    ports:
      - "{port}:3000"
    command: node -e "const http=require('http');http.createServer((req,res)=>res.end('Tailwind CSS Ready')).listen(3000)"
"""
        },
        "supabase": {
            "name": "Supabase Postgres Stack",
            "category": "Backend / BaaS",
            "description": "PostgreSQL + PostgREST starter container.",
            "default_port": 54321,
            "default_env": {"POSTGRES_PASSWORD": "crosspanel_supabase_pass"},
            "compose": """version: '3.8'
services:
  db:
    image: postgres:16-alpine
    container_name: {app_name}_supabase_db
    restart: always
    ports:
      - "{port}:5432"
    environment:
      POSTGRES_PASSWORD: {POSTGRES_PASSWORD}
"""
        },
        "flask": {
            "name": "Flask Microservice",
            "category": "Python",
            "description": "Lightweight WSGI Python web application framework.",
            "default_port": 5000,
            "default_env": {},
            "compose": """version: '3.8'
services:
  flask:
    image: python:3.11-slim
    container_name: {app_name}_flask
    restart: always
    ports:
      - "{port}:5000"
    command: python -m http.server 5000
"""
        },
        "golang": {
            "name": "Golang Service",
            "category": "Runtime",
            "description": "Go language build and HTTP service container.",
            "default_port": 8082,
            "default_env": {},
            "compose": """version: '3.8'
services:
  golang:
    image: golang:1.23-alpine
    container_name: {app_name}_golang
    restart: always
    ports:
      - "{port}:8080"
    command: sh -c "while true; do sleep 3600; done"
"""
        },
        "rust": {
            "name": "Rust Service",
            "category": "Runtime",
            "description": "Rust toolchain container environment.",
            "default_port": 8083,
            "default_env": {},
            "compose": """version: '3.8'
services:
  rust:
    image: rust:1-alpine
    container_name: {app_name}_rust
    restart: always
    ports:
      - "{port}:8080"
    command: sh -c "while true; do sleep 3600; done"
"""
        },
        "dotnet": {
            "name": ".NET SDK (C# / ASP.NET)",
            "category": "Runtime",
            "description": "Official Microsoft .NET 8 SDK & ASP.NET Core container.",
            "default_port": 5000,
            "default_env": {"ASPNETCORE_ENVIRONMENT": "Production"},
            "compose": """version: '3.8'
services:
  dotnet:
    image: mcr.microsoft.com/dotnet/sdk:8.0
    container_name: {app_name}_dotnet
    restart: always
    ports:
      - "{port}:5000"
    command: sh -c "while true; do sleep 3600; done"
"""
        },
        "flutter": {
            "name": "Flutter SDK",
            "category": "Runtime",
            "description": "Official Flutter & Dart SDK container for building Flutter Web apps.",
            "default_port": 8080,
            "default_env": {},
            "compose": """version: '3.8'
services:
  flutter:
    image: ghcr.io/cirruslabs/flutter:stable
    container_name: {app_name}_flutter
    restart: always
    ports:
      - "{port}:8080"
    command: sh -c "while true; do sleep 3600; done"
"""
        },
        "python": {
            "name": "Python Runtime",
            "category": "Runtime",
            "description": "Python 3.12 runtime container environment.",
            "default_port": 8000,
            "default_env": {},
            "compose": """version: '3.8'
services:
  python:
    image: python:3.12-slim
    container_name: {app_name}_python
    restart: always
    ports:
      - "{port}:8000"
    command: python -m http.server 8000
"""
        },
        "java": {
            "name": "Java (OpenJDK 21)",
            "category": "Runtime",
            "description": "Eclipse Temurin OpenJDK 21 runtime & Spring Boot container.",
            "default_port": 8080,
            "default_env": {},
            "compose": """version: '3.8'
services:
  java:
    image: eclipse-temurin:21-jdk-alpine
    container_name: {app_name}_java
    restart: always
    ports:
      - "{port}:8080"
    command: sh -c "while true; do sleep 3600; done"
"""
        },
        "ruby": {
            "name": "Ruby Runtime",
            "category": "Runtime",
            "description": "Ruby 3.3 runtime container for Rails & Sinatra apps.",
            "default_port": 3000,
            "default_env": {},
            "compose": """version: '3.8'
services:
  ruby:
    image: ruby:3.3-alpine
    container_name: {app_name}_ruby
    restart: always
    ports:
      - "{port}:3000"
    command: sh -c "while true; do sleep 3600; done"
"""
        },
        "bun": {
            "name": "Bun Runtime",
            "category": "Runtime",
            "description": "All-in-one fast JavaScript & TypeScript runtime and bundler.",
            "default_port": 3000,
            "default_env": {},
            "compose": """version: '3.8'
services:
  bun:
    image: oven/bun:1-alpine
    container_name: {app_name}_bun
    restart: always
    ports:
      - "{port}:3000"
    command: sh -c "while true; do sleep 3600; done"
"""
        },
        "deno": {
            "name": "Deno Runtime",
            "category": "Runtime",
            "description": "Secure TypeScript & JavaScript runtime.",
            "default_port": 8000,
            "default_env": {},
            "compose": """version: '3.8'
services:
  deno:
    image: denoland/deno:alpine
    container_name: {app_name}_deno
    restart: always
    ports:
      - "{port}:8000"
    command: sh -c "while true; do sleep 3600; done"
"""
        },
        "apache": {
            "name": "Apache HTTP Server",
            "category": "Web",
            "description": "Apache HTTP web server container.",
            "default_port": 80,
            "default_env": {},
            "compose": """version: '3.8'
services:
  apache:
    image: httpd:2.4-alpine
    container_name: {app_name}_apache
    restart: always
    ports:
      - "{port}:80"
"""
        },
        "caddy": {
            "name": "Caddy Server",
            "category": "Web",
            "description": "Automatic HTTPS web server and reverse proxy.",
            "default_port": 80,
            "default_env": {},
            "compose": """version: '3.8'
services:
  caddy:
    image: caddy:2-alpine
    container_name: {app_name}_caddy
    restart: always
    ports:
      - "{port}:80"
"""
        },
        "traefik": {
            "name": "Traefik Proxy",
            "category": "Web",
            "description": "Modern cloud-native edge router and reverse proxy.",
            "default_port": 8080,
            "default_env": {},
            "compose": """version: '3.8'
services:
  traefik:
    image: traefik:v3.2
    container_name: {app_name}_traefik
    restart: always
    command: --api.insecure=true --providers.docker=false
    ports:
      - "{port}:8080"
"""
        },
        "mariadb": {
            "name": "MariaDB",
            "category": "Database",
            "description": "Community-developed relational fork of MySQL.",
            "default_port": 3306,
            "default_env": {"MARIADB_ROOT_PASSWORD": "crosspanel_mariadb_pass"},
            "compose": """version: '3.8'
services:
  mariadb:
    image: mariadb:11
    container_name: {app_name}_mariadb
    restart: always
    ports:
      - "{port}:3306"
    environment:
      MARIADB_ROOT_PASSWORD: {MARIADB_ROOT_PASSWORD}
    volumes:
      - {app_name}_mariadb_data:/var/lib/mysql

volumes:
  {app_name}_mariadb_data:
"""
        },
        "sqlite": {
            "name": "SQLite",
            "category": "Database",
            "description": "Embedded serverless SQL database engine.",
            "default_port": 0,
            "default_env": {},
            "compose": """version: '3.8'
services:
  sqlite:
    image: keinos/sqlite3:latest
    container_name: {app_name}_sqlite
    restart: always
    command: sh -c "while true; do sleep 3600; done"
"""
        },
        "memcached": {
            "name": "Memcached",
            "category": "Cache",
            "description": "Distributed high-performance memory object caching system.",
            "default_port": 11211,
            "default_env": {},
            "compose": """version: '3.8'
services:
  memcached:
    image: memcached:1.6-alpine
    container_name: {app_name}_memcached
    restart: always
    ports:
      - "{port}:11211"
"""
        },
        "rabbitmq": {
            "name": "RabbitMQ",
            "category": "Queue",
            "description": "Message broker & AMQP streaming server with management UI.",
            "default_port": 15672,
            "default_env": {"RABBITMQ_DEFAULT_USER": "admin", "RABBITMQ_DEFAULT_PASS": "crosspanel_rmq"},
            "compose": """version: '3.8'
services:
  rabbitmq:
    image: rabbitmq:3-management-alpine
    container_name: {app_name}_rabbitmq
    restart: always
    ports:
      - "{port}:15672"
      - "{amqp_port}:5672"
    environment:
      RABBITMQ_DEFAULT_USER: {RABBITMQ_DEFAULT_USER}
      RABBITMQ_DEFAULT_PASS: {RABBITMQ_DEFAULT_PASS}
"""
        },
        "grafana": {
            "name": "Grafana",
            "category": "Monitoring",
            "description": "Observability dashboards, alerts, and time-series visualization.",
            "default_port": 3000,
            "default_env": {"GF_SECURITY_ADMIN_PASSWORD": "admin"},
            "compose": """version: '3.8'
services:
  grafana:
    image: grafana/grafana:latest
    container_name: {app_name}_grafana
    restart: always
    ports:
      - "{port}:3000"
    environment:
      GF_SECURITY_ADMIN_PASSWORD: {GF_SECURITY_ADMIN_PASSWORD}
    volumes:
      - {app_name}_grafana_data:/var/lib/grafana

volumes:
  {app_name}_grafana_data:
"""
        },
        "prometheus": {
            "name": "Prometheus",
            "category": "Monitoring",
            "description": "Systems monitoring and alerting time-series database.",
            "default_port": 9090,
            "default_env": {},
            "compose": """version: '3.8'
services:
  prometheus:
    image: prom/prometheus:latest
    container_name: {app_name}_prometheus
    restart: always
    ports:
      - "{port}:9090"
"""
        },
        "portainer": {
            "name": "Portainer CE",
            "category": "Containers",
            "description": "Visual Docker & container stack management interface.",
            "default_port": 9443,
            "default_env": {},
            "compose": """version: '3.8'
services:
  portainer:
    image: portainer/portainer-ce:latest
    container_name: {app_name}_portainer
    restart: always
    ports:
      - "{port}:9443"
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - {app_name}_portainer_data:/data

volumes:
  {app_name}_portainer_data:
"""
        },
        "n8n": {
            "name": "n8n Automation",
            "category": "Automation",
            "description": "Self-hosted workflow automation & API integration engine.",
            "default_port": 5678,
            "default_env": {},
            "compose": """version: '3.8'
services:
  n8n:
    image: docker.n8n.io/n8nio/n8n:latest
    container_name: {app_name}_n8n
    restart: always
    ports:
      - "{port}:5678"
    volumes:
      - {app_name}_n8n_data:/home/node/.n8n

volumes:
  {app_name}_n8n_data:
"""
        },
        "minio": {
            "name": "MinIO Object Storage",
            "category": "Storage",
            "description": "High-performance S3-compatible object storage server & console.",
            "default_port": 9000,
            "default_env": {"MINIO_ROOT_USER": "admin", "MINIO_ROOT_PASSWORD": "crosspanel_minio"},
            "compose": """version: '3.8'
services:
  minio:
    image: minio/minio:latest
    container_name: {app_name}_minio
    restart: always
    command: server /data --console-address ":9001"
    ports:
      - "{port}:9000"
      - "{console_port}:9001"
    environment:
      MINIO_ROOT_USER: {MINIO_ROOT_USER}
      MINIO_ROOT_PASSWORD: {MINIO_ROOT_PASSWORD}
    volumes:
      - {app_name}_minio_data:/data

volumes:
  {app_name}_minio_data:
"""
        },
        "uptime-kuma": {
            "name": "Uptime Kuma",
            "category": "Monitoring",
            "description": "Self-hosted uptime monitoring dashboard for HTTP, TCP & DNS.",
            "default_port": 3001,
            "default_env": {},
            "compose": """version: '3.8'
services:
  uptime-kuma:
    image: louislam/uptime-kuma:1
    container_name: {app_name}_uptime_kuma
    restart: always
    ports:
      - "{port}:3001"
    volumes:
      - {app_name}_kuma_data:/app/data

volumes:
  {app_name}_kuma_data:
"""
        },
        "gitea": {
            "name": "Gitea Git Server",
            "category": "Git & DevOps",
            "description": "Lightweight self-hosted Git service with CI/CD & packages.",
            "default_port": 3000,
            "default_env": {},
            "compose": """version: '3.8'
services:
  gitea:
    image: gitea/gitea:latest
    container_name: {app_name}_gitea
    restart: always
    ports:
      - "{port}:3000"
    volumes:
      - {app_name}_gitea_data:/data

volumes:
  {app_name}_gitea_data:
"""
        },
        "ghost": {
            "name": "Ghost CMS",
            "category": "CMS",
            "description": "Modern headless publishing & blog CMS built on Node.js.",
            "default_port": 2368,
            "default_env": {"NODE_ENV": "development"},
            "compose": """version: '3.8'
services:
  ghost:
    image: ghost:5-alpine
    container_name: {app_name}_ghost
    restart: always
    ports:
      - "{port}:2368"
    environment:
      NODE_ENV: {NODE_ENV}
    volumes:
      - {app_name}_ghost_data:/var/lib/ghost/content

volumes:
  {app_name}_ghost_data:
"""
        },
        "nestjs": {
            "name": "NestJS API",
            "category": "Backend API",
            "description": "Progressive Node.js framework for enterprise TypeScript APIs.",
            "default_port": 3000,
            "default_env": {"NODE_ENV": "production"},
            "compose": """version: '3.8'
services:
  nestjs:
    image: node:20-alpine
    container_name: {app_name}_nestjs
    restart: always
    ports:
      - "{port}:3000"
    command: sh -c "while true; do sleep 3600; done"
"""
        },
        "svelte": {
            "name": "SvelteKit App",
            "category": "Frontend",
            "description": "Cybernetically enhanced frontend & SvelteKit compiler.",
            "default_port": 5173,
            "default_env": {},
            "compose": """version: '3.8'
services:
  svelte:
    image: node:20-alpine
    container_name: {app_name}_svelte
    restart: always
    ports:
      - "{port}:5173"
    command: sh -c "while true; do sleep 3600; done"
"""
        },
        "spring": {
            "name": "Spring Boot",
            "category": "Backend API",
            "description": "Production-ready Java Spring Boot web framework container.",
            "default_port": 8080,
            "default_env": {},
            "compose": """version: '3.8'
services:
  spring:
    image: eclipse-temurin:21-jdk-alpine
    container_name: {app_name}_spring
    restart: always
    ports:
      - "{port}:8080"
    command: sh -c "while true; do sleep 3600; done"
"""
        },
        "cloudflared": {
            "name": "Cloudflare Tunnel",
            "category": "DevOps",
            "description": "Cloudflare Argo Tunnel client container.",
            "default_port": 0,
            "default_env": {},
            "compose": """version: '3.8'
services:
  cloudflared:
    image: cloudflare/cloudflared:latest
    container_name: {app_name}_cloudflared
    restart: always
    command: tunnel --no-autoupdate --version
"""
        },
        "pm2": {
            "name": "PM2 Process Runtime",
            "category": "DevOps",
            "description": "Node.js production process manager container.",
            "default_port": 9615,
            "default_env": {},
            "compose": """version: '3.8'
services:
  pm2:
    image: keymetrics/pm2:latest-alpine
    container_name: {app_name}_pm2
    restart: always
    ports:
      - "{port}:9615"
    command: sh -c "while true; do sleep 3600; done"
"""
        },
        "ffmpeg": {
            "name": "FFmpeg Media Engine",
            "category": "Tools",
            "description": "Cross-platform audio/video transcoding container.",
            "default_port": 0,
            "default_env": {},
            "compose": """version: '3.8'
services:
  ffmpeg:
    image: linuxserver/ffmpeg:latest
    container_name: {app_name}_ffmpeg
    restart: always
    entrypoint: sh -c "while true; do sleep 3600; done"
"""
        },
        "supervisor": {
            "name": "Supervisor",
            "category": "DevOps",
            "description": "Process control system container.",
            "default_port": 9001,
            "default_env": {},
            "compose": """version: '3.8'
services:
  supervisor:
    image: ubuntu:24.04
    container_name: {app_name}_supervisor
    restart: always
    command: sh -c "while true; do sleep 3600; done"
"""
        }
    }

    @classmethod
    def resolve_docker_bin(cls) -> Optional[str]:
        found = shutil.which("docker")
        if found:
            return found
        candidates = [
            "/Applications/Docker.app/Contents/Resources/bin/docker",
            "/opt/homebrew/bin/docker",
            "/usr/local/bin/docker",
            "/usr/bin/docker",
            "C:\\Program Files\\Docker\\Docker\\resources\\bin\\docker.exe",
        ]
        for path in candidates:
            if os.path.exists(path):
                return path
        return None

    @classmethod
    async def run_cmd(cls, cmd_list: List[str], cwd: Optional[str] = None, timeout: float = 30.0) -> Dict[str, Any]:
        try:
            resolved_cmd = list(cmd_list)
            env = os.environ.copy()
            if resolved_cmd and resolved_cmd[0] == "docker":
                docker_bin = cls.resolve_docker_bin()
                if not docker_bin:
                    return {"success": False, "stdout": "", "stderr": "Docker CLI not found on this host.", "exit_code": -1}
                resolved_cmd[0] = docker_bin
                bin_dir = os.path.dirname(docker_bin)
                if bin_dir and bin_dir not in env.get("PATH", ""):
                    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"

            try:
                proc = await asyncio.create_subprocess_exec(
                    *resolved_cmd,
                    cwd=cwd,
                    env=env,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
                return {
                    "success": proc.returncode == 0,
                    "stdout": stdout.decode("utf-8", errors="ignore").strip(),
                    "stderr": stderr.decode("utf-8", errors="ignore").strip(),
                    "exit_code": proc.returncode
                }
            except NotImplementedError:
                import subprocess as _sp

                def _run_sync() -> Dict[str, Any]:
                    creationflags = getattr(_sp, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
                    try:
                        cp = _sp.run(
                            resolved_cmd,
                            cwd=cwd,
                            env=env,
                            stdin=_sp.DEVNULL,
                            stdout=_sp.PIPE,
                            stderr=_sp.PIPE,
                            timeout=timeout,
                            creationflags=creationflags,
                        )
                        return {
                            "success": cp.returncode == 0,
                            "stdout": (cp.stdout or b"").decode("utf-8", errors="ignore").strip(),
                            "stderr": (cp.stderr or b"").decode("utf-8", errors="ignore").strip(),
                            "exit_code": cp.returncode,
                        }
                    except _sp.TimeoutExpired:
                        return {"success": False, "stdout": "", "stderr": "Command timed out", "exit_code": -1}
                    except FileNotFoundError:
                        return {"success": False, "stdout": "", "stderr": f"Command not found: {cmd_list[0]}", "exit_code": -1}

                return await asyncio.to_thread(_run_sync)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except Exception:
                pass
            return {"success": False, "stdout": "", "stderr": "Command timed out", "exit_code": -1}
        except FileNotFoundError:
            return {"success": False, "stdout": "", "stderr": f"Command not found: {cmd_list[0]}", "exit_code": -1}
        except Exception as e:
            return {"success": False, "stdout": "", "stderr": str(e), "exit_code": -1}

    @classmethod
    async def run_cmd_stream(
        cls,
        cmd_list: List[str],
        task_id: Optional[str] = None,
        cwd: Optional[str] = None,
        timeout: float = 180.0,
    ) -> Dict[str, Any]:
        """Run a Docker command while streaming stdout/stderr lines live into TaskQueueManager."""
        if not task_id:
            return await cls.run_cmd(cmd_list, cwd=cwd, timeout=timeout)

        from app.services.task_queue import TaskQueueManager

        resolved_cmd = list(cmd_list)
        env = os.environ.copy()
        if resolved_cmd and resolved_cmd[0] == "docker":
            docker_bin = cls.resolve_docker_bin()
            if not docker_bin:
                msg = "Docker CLI not found on this host."
                TaskQueueManager.append_log(task_id, f"[error] {msg}")
                return {"success": False, "stdout": "", "stderr": msg, "exit_code": -1}
            resolved_cmd[0] = docker_bin
            bin_dir = os.path.dirname(docker_bin)
            if bin_dir and bin_dir not in env.get("PATH", ""):
                env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"

        collected: List[str] = []
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *resolved_cmd,
                cwd=cwd,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )

            async def _drain() -> None:
                assert proc is not None and proc.stdout is not None
                buf = ""
                while True:
                    chunk = await proc.stdout.read(1024)
                    if not chunk:
                        break
                    buf += chunk.decode("utf-8", errors="ignore").replace("\r\n", "\n").replace("\r", "\n")
                    while "\n" in buf:
                        line, buf = buf.split("\n", 1)
                        clean = line.strip()
                        if clean:
                            collected.append(clean)
                            TaskQueueManager.append_log(task_id, clean)
                if buf.strip():
                    clean = buf.strip()
                    collected.append(clean)
                    TaskQueueManager.append_log(task_id, clean)

            await asyncio.wait_for(_drain(), timeout=timeout)
            rc = await asyncio.wait_for(proc.wait(), timeout=10.0)
            joined = "\n".join(collected)
            return {
                "success": rc == 0,
                "stdout": joined if rc == 0 else "",
                "stderr": "" if rc == 0 else joined,
                "exit_code": rc,
            }
        except NotImplementedError:
            res = await cls.run_cmd(cmd_list, cwd=cwd, timeout=timeout)
            out = res.get("stdout") or res.get("stderr") or ""
            if out:
                TaskQueueManager.append_log(task_id, out)
            return res
        except asyncio.TimeoutError:
            if proc is not None:
                try:
                    proc.kill()
                except Exception:
                    pass
            TaskQueueManager.append_log(task_id, "[error] Docker command timed out.")
            return {"success": False, "stdout": "\n".join(collected), "stderr": "Command timed out", "exit_code": -1}
        except Exception as exc:
            TaskQueueManager.append_log(task_id, f"[error] {exc}")
            return {"success": False, "stdout": "", "stderr": str(exc), "exit_code": -1}

    @classmethod
    async def is_docker_running(cls) -> bool:
        if not cls.resolve_docker_bin():
            return False
        try:
            res = await cls.run_cmd(["docker", "info"], timeout=4.0)
            return res.get("success", False)
        except Exception:
            return False

    @classmethod
    async def list_containers(cls) -> List[Dict[str, Any]]:
        if not cls.resolve_docker_bin():
            return []
        cmd = ["docker", "ps", "-a", "--format", "{{json .}}"]
        res = await cls.run_cmd(cmd, timeout=10.0)
        containers = []
        if res["success"] and res["stdout"]:
            for line in res["stdout"].strip().splitlines():
                if line.strip():
                    try:
                        containers.append(json.loads(line))
                    except Exception:
                        pass
        return containers

    @staticmethod
    def _apply_template_version(compose_content: str, template_key: str, version: Optional[str]) -> str:
        """Apply a requested version/tag cleanly to the primary service image in a compose template."""
        import re

        raw = (version or "").strip()
        if not raw or raw.lower() == "latest":
            return compose_content
        clean = re.sub(r"\s*\bLTS\b", "", raw, flags=re.IGNORECASE).strip()
        clean = re.sub(r"^v(?=\d)", "", clean, flags=re.IGNORECASE)
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*$", clean):
            return compose_content

        # Per-template suffix rules so official Docker Hub tags resolve reliably
        tag_rules = {
            "wordpress": f"wordpress:{clean}",
            "nodejs": f"node:{clean}-alpine",
            "react": f"nginx:alpine",
            "nextjs": f"node:20-alpine",
            "vuejs": f"nginx:alpine",
            "express": f"node:20-alpine",
            "postgres": f"postgres:{clean}-alpine",
            "mysql": f"mysql:{clean}",
            "mariadb": f"mariadb:{clean}",
            "redis": f"redis:{clean}-alpine",
            "mongodb": f"mongo:{clean}",
            "nginx": f"nginx:{clean}-alpine",
            "apache": f"httpd:{clean}-alpine",
            "caddy": f"caddy:{clean}-alpine",
            "traefik": f"traefik:v{clean}",
            "php-fpm": f"php:{clean}-fpm-alpine",
            "golang": f"golang:{clean}-alpine",
            "rust": f"rust:{clean}-alpine",
            "dotnet": f"mcr.microsoft.com/dotnet/sdk:{clean}",
            "flutter": f"ghcr.io/cirruslabs/flutter:{clean}",
            "python": f"python:{clean}-slim",
            "java": f"eclipse-temurin:{clean}-jdk-alpine",
            "ruby": f"ruby:{clean}-alpine",
            "bun": f"oven/bun:{clean}-alpine",
            "deno": f"denoland/deno:{clean}",
            "memcached": f"memcached:{clean}-alpine",
            "rabbitmq": f"rabbitmq:{clean}-management-alpine",
            "phpmyadmin": f"phpmyadmin/phpmyadmin:{clean}",
            "grafana": f"grafana/grafana:{clean}",
            "prometheus": f"prom/prometheus:v{clean}",
            "gitea": f"gitea/gitea:{clean}",
            "n8n": f"docker.n8n.io/n8nio/n8n:{clean}",
            "portainer": f"portainer/portainer-ce:{clean}",
            "uptime-kuma": f"louislam/uptime-kuma:{clean}",
            "ghost": f"ghost:{clean}-alpine",
        }
        new_img = tag_rules.get(template_key)
        if not new_img:
            return compose_content

        # Replace the last image line (for wordpress, db is first and wordpress is second)
        lines = compose_content.splitlines()
        target_idx = -1
        for idx, line in enumerate(lines):
            if line.strip().startswith("image:"):
                if template_key == "wordpress" and "mariadb" in line:
                    continue
                target_idx = idx
                break
        if target_idx >= 0:
            indent = lines[target_idx][: len(lines[target_idx]) - len(lines[target_idx].lstrip())]
            lines[target_idx] = f"{indent}image: {new_img}"
            return "\n".join(lines) + ("\n" if compose_content.endswith("\n") else "")
        return compose_content

    @classmethod
    async def deploy_template(
        cls,
        app_name: str,
        template_key: str,
        port: int,
        env_vars: Optional[Dict[str, str]] = None,
        version: Optional[str] = None,
        restart_policy: Optional[str] = None,
        extra_volumes: Optional[List[str]] = None,
        network: Optional[str] = None,
        task_id: Optional[str] = None,
        storage_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        if template_key not in cls.TEMPLATES:
            return {"success": False, "message": f"Template {template_key} not found"}

        from app.services.env_sync_service import format_env_text
        from app.services.storage_service import StorageService

        template_def = cls.TEMPLATES[template_key]
        base_projects_dir = StorageService.get_projects_root(storage_path)
        app_dir = os.path.join(base_projects_dir, app_name)
        os.makedirs(app_dir, exist_ok=True)

        combined_env = dict(template_def.get("default_env", {}))
        if env_vars:
            for k, v in env_vars.items():
                ks = str(k).strip()
                if ks:
                    combined_env[ks] = str(v)

        # Avoid secondary host port collisions when running multiple MinIO / RabbitMQ instances
        console_port = 9001 if int(port) == 9000 else int(port) + 1
        amqp_port = 5672 if int(port) == 15672 else max(5673, int(port) - 10000)

        # Substitute format variables
        format_dict = {
            "app_name": app_name.lower().replace(" ", "_").replace(".", "_"),
            "port": port,
            "console_port": console_port,
            "amqp_port": amqp_port,
        }
        format_dict.update(combined_env)

        compose_content = template_def["compose"]
        for k, v in format_dict.items():
            compose_content = compose_content.replace(f"{{{k}}}", str(v))
        compose_content = cls._apply_template_version(compose_content, template_key, version)

        # Write real .env file inside app_dir so Docker Compose & containers load all variables
        env_file_path = os.path.join(app_dir, ".env")
        if combined_env:
            with open(env_file_path, "w", encoding="utf-8") as ef:
                ef.write(format_env_text(combined_env) + "\n")

        # Apply extra custom env vars, restart policy, extra volumes, and optional network into Compose YAML
        valid_restart = (restart_policy or "").strip().lower()
        if valid_restart not in ("always", "unless-stopped", "on-failure", "no"):
            valid_restart = ""
        clean_volumes = [str(v).strip() for v in (extra_volumes or []) if str(v).strip() and ":" in str(v)]
        clean_network = (network or "").strip()

        if combined_env or valid_restart or clean_volumes or clean_network:
            try:
                parsed = yaml.safe_load(compose_content)
                if isinstance(parsed, dict) and isinstance(parsed.get("services"), dict) and parsed["services"]:
                    svc_names = list(parsed["services"].keys())
                    # Primary service is the last service (e.g. wordpress comes after db)
                    primary_svc_name = svc_names[-1]
                    for sname in svc_names:
                        svc = parsed["services"].get(sname)
                        if not isinstance(svc, dict):
                            continue
                        if valid_restart:
                            svc["restart"] = valid_restart
                        if clean_network:
                            nets = svc.get("networks")
                            if isinstance(nets, list):
                                if clean_network not in nets:
                                    nets.append(clean_network)
                            elif isinstance(nets, dict):
                                nets.setdefault(clean_network, {})
                            else:
                                svc["networks"] = [clean_network]
                    primary_svc = parsed["services"].get(primary_svc_name)
                    if isinstance(primary_svc, dict):
                        if combined_env:
                            # Attach .env via env_file and also merge extra custom vars into environment
                            ef_list = primary_svc.get("env_file")
                            if isinstance(ef_list, list):
                                if ".env" not in ef_list:
                                    ef_list.append(".env")
                            elif isinstance(ef_list, str):
                                if ef_list != ".env":
                                    primary_svc["env_file"] = [ef_list, ".env"]
                            else:
                                primary_svc["env_file"] = [".env"]

                            env_block = primary_svc.get("environment")
                            if isinstance(env_block, dict):
                                for ek, ev in combined_env.items():
                                    env_block[ek] = ev
                            elif isinstance(env_block, list):
                                existing_keys = {str(item).split("=", 1)[0].strip() for item in env_block}
                                for ek, ev in combined_env.items():
                                    if ek not in existing_keys:
                                        env_block.append(f"{ek}={ev}")
                            else:
                                primary_svc["environment"] = dict(combined_env)
                        if clean_volumes:
                            vols = primary_svc.get("volumes")
                            if not isinstance(vols, list):
                                vols = []
                                primary_svc["volumes"] = vols
                            for cv in clean_volumes:
                                if cv not in vols:
                                    vols.append(cv)
                                # Register named volume if source doesn't look like a host path
                                src_part = cv.split(":", 1)[0].strip()
                                if src_part and not src_part.startswith(("/", ".", "~")) and "\\" not in src_part:
                                    top_vols = parsed.setdefault("volumes", {})
                                    if isinstance(top_vols, dict) and src_part not in top_vols:
                                        top_vols[src_part] = None
                    if clean_network:
                        top_nets = parsed.setdefault("networks", {})
                        if isinstance(top_nets, dict) and clean_network not in top_nets:
                            top_nets[clean_network] = {"external": True}
                    compose_content = yaml.safe_dump(parsed, sort_keys=False)
            except Exception:
                pass

        compose_file = os.path.join(app_dir, "docker-compose.yml")
        with open(compose_file, "w", encoding="utf-8") as f:
            f.write(compose_content)

        if task_id:
            from app.services.task_queue import TaskQueueManager
            TaskQueueManager.append_log(task_id, f"Generated {compose_file}" + (f" and {env_file_path}" if combined_env else ""))

        is_docker = await cls.is_docker_running()
        if is_docker:
            if task_id:
                from app.services.task_queue import TaskQueueManager
                TaskQueueManager.append_log(task_id, f"$ docker compose up -d (in {app_dir})")
            res = await cls.run_cmd_stream(["docker", "compose", "up", "-d"], task_id=task_id, cwd=app_dir, timeout=180.0)
            return {
                "success": res["success"],
                "message": f"Container {app_name} deployed successfully on port {port}." if res["success"] else (res["stderr"] or res["stdout"]),
                "compose_yaml": compose_content,
                "env_file": env_file_path if combined_env else "",
                "env_vars": combined_env,
                "app_dir": app_dir,
                "docker_active": True
            }
        else:
            return {
                "success": False,
                "message": f"Docker engine is not running or not installed. Start Docker or choose Native OS mode. (Compose saved to {compose_file})",
                "compose_yaml": compose_content,
                "env_file": env_file_path if combined_env else "",
                "env_vars": combined_env,
                "app_dir": app_dir,
                "docker_active": False
            }

    @classmethod
    async def update_compose_port(
        cls,
        app_name: str,
        old_port: int,
        new_port: int,
        restart: bool = True,
    ) -> Dict[str, Any]:
        """Rewrite host port binding in a compose stack and optionally recreate the container."""
        import re

        app_dir = os.path.join(settings.PROJECTS_DIR, app_name)
        compose_file = os.path.join(app_dir, "docker-compose.yml")
        if not os.path.isfile(compose_file):
            return {"success": True, "compose_yaml": "", "updated": False}
        raw = open(compose_file, "r", encoding="utf-8", errors="replace").read()
        updated = re.sub(
            rf'(["\']?){int(old_port)}:(\d+)(["\']?)',
            rf"\g<1>{int(new_port)}:\g<2>\g<3>",
            raw,
            count=1,
        )
        if updated == raw:
            # Fallback: rewrite first port mapping entry
            updated = re.sub(
                r'(-\s*["\']?)\d+:(\d+)(["\']?)',
                rf"\g<1>{int(new_port)}:\g<2>\g<3>",
                raw,
                count=1,
            )
        with open(compose_file, "w", encoding="utf-8") as f:
            f.write(updated)
        if restart and await cls.is_docker_running():
            res = await cls.run_cmd(["docker", "compose", "up", "-d", "--force-recreate"], cwd=app_dir, timeout=120.0)
            return {"success": res["success"], "compose_yaml": updated, "updated": True, "message": res["stdout"] or res["stderr"]}
        return {"success": True, "compose_yaml": updated, "updated": True}

    @classmethod
    async def deploy_custom_compose(
        cls,
        app_name: str,
        compose_yaml: str,
        task_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        app_dir = os.path.join(settings.PROJECTS_DIR, app_name)
        os.makedirs(app_dir, exist_ok=True)
        compose_file = os.path.join(app_dir, "docker-compose.yml")
        with open(compose_file, "w", encoding="utf-8") as f:
            f.write(compose_yaml)

        if task_id:
            from app.services.task_queue import TaskQueueManager
            TaskQueueManager.append_log(task_id, f"Saved {compose_file}")

        is_docker = await cls.is_docker_running()
        if is_docker:
            if task_id:
                from app.services.task_queue import TaskQueueManager
                TaskQueueManager.append_log(task_id, f"$ docker compose up -d (in {app_dir})")
            res = await cls.run_cmd_stream(["docker", "compose", "up", "-d"], task_id=task_id, cwd=app_dir, timeout=180.0)
            return {
                "success": res["success"],
                "message": "Custom Docker Compose executed successfully." if res["success"] else (res["stderr"] or res["stdout"]),
                "docker_active": True
            }
        else:
            return {
                "success": False,
                "message": "Docker engine is not running or not installed. Start Docker to launch Compose stacks.",
                "docker_active": False
            }

    @classmethod
    async def get_container_logs(cls, container_name: str, lines: int = 100) -> str:
        is_docker = await cls.is_docker_running()
        if not is_docker:
            return f"[INFO] Docker service is currently not running.\n[CONFIG] Target container: {container_name}\n[STATUS] Ready to stream logs when Docker daemon starts."
        
        res = await cls.run_cmd(["docker", "logs", "--tail", str(lines), container_name])
        return res["stdout"] or res["stderr"] or "No logs available."

    @classmethod
    async def stop_container(cls, container_name: str) -> Dict[str, Any]:
        is_docker = await cls.is_docker_running()
        if not is_docker:
            return {"success": True, "message": f"Container {container_name} marked as stopped."}
        res = await cls.run_cmd(["docker", "stop", container_name])
        return {"success": res["success"], "message": res["stdout"] or res["stderr"]}

    @classmethod
    async def start_container(cls, container_name: str) -> Dict[str, Any]:
        is_docker = await cls.is_docker_running()
        if not is_docker:
            return {"success": True, "message": f"Container {container_name} marked as started."}
        res = await cls.run_cmd(["docker", "start", container_name])
        return {"success": res["success"], "message": res["stdout"] or res["stderr"]}

    @classmethod
    async def restart_container(cls, container_name: str) -> Dict[str, Any]:
        is_docker = await cls.is_docker_running()
        if not is_docker:
            return {"success": True, "message": f"Container {container_name} restarted."}
        res = await cls.run_cmd(["docker", "restart", container_name])
        return {"success": res["success"], "message": res["stdout"] or res["stderr"]}

    @classmethod
    async def delete_container(cls, container_name: str) -> Dict[str, Any]:
        is_docker = await cls.is_docker_running()
        if not is_docker:
            return {"success": True, "message": f"Container {container_name} removed from registry."}
        res = await cls.run_cmd(["docker", "rm", "-f", container_name])
        return {"success": res["success"], "message": res["stdout"] or res["stderr"]}

    STANDARD_SERVICE_CONTAINERS = {
        "nginx": {
            "container_name": "crosspanel_nginx",
            "image": "nginx:alpine",
            "port": 80,
            "args": ["-p", "80:80", "nginx:alpine"]
        },
        "apache": {
            "container_name": "crosspanel_apache",
            "image": "httpd:alpine",
            "port": 8081,
            "args": ["-p", "8081:80", "httpd:alpine"]
        },
        "php-fpm": {
            "container_name": "crosspanel_phpfpm",
            "image": "php:8.2-fpm-alpine",
            "port": 9000,
            "args": ["-p", "9000:9000", "php:8.2-fpm-alpine"]
        },
        "mariadb": {
            "container_name": "crosspanel_mariadb",
            "image": "mariadb:10.11",
            "port": 3306,
            "args": ["-p", "3306:3306", "-e", "MYSQL_ROOT_PASSWORD=crosspanel", "mariadb:10.11"]
        },
        "mysql": {
            "container_name": "crosspanel_mysql",
            "image": "mysql:8.4",
            "port": 3306,
            "args": ["-p", "3306:3306", "-e", "MYSQL_ROOT_PASSWORD=crosspanel", "mysql:8.4"]
        },
        "redis": {
            "container_name": "crosspanel_redis",
            "image": "redis:alpine",
            "port": 6379,
            "args": ["-p", "6379:6379", "redis:alpine"]
        },
        "postgresql": {
            "container_name": "crosspanel_postgres",
            "image": "postgres:16-alpine",
            "port": 5432,
            "args": ["-p", "5432:5432", "-e", "POSTGRES_PASSWORD=crosspanel", "postgres:16-alpine"]
        },
        "mongodb": {
            "container_name": "crosspanel_mongodb",
            "image": "mongo:7",
            "port": 27017,
            "args": ["-p", "27017:27017", "mongo:7"]
        },
        "memcached": {
            "container_name": "crosspanel_memcached",
            "image": "memcached:alpine",
            "port": 11211,
            "args": ["-p", "11211:11211", "memcached:alpine"]
        },
        "supervisor": {
            "container_name": "crosspanel_supervisor",
            "image": "ochinchina/supervisord:latest",
            "port": 9001,
            "args": ["-p", "9001:9001", "ochinchina/supervisord:latest"]
        }
    }

    @classmethod
    async def get_service_container_info(cls, service_name: str) -> Dict[str, Any]:
        target = cls.STANDARD_SERVICE_CONTAINERS.get(service_name.lower())
        cname = target["container_name"] if target else f"crosspanel_{service_name.lower().replace('-', '_')}"
        image = target["image"] if target else f"{service_name}:latest"
        port = target["port"] if target else 80

        is_docker = await cls.is_docker_running()
        if not is_docker:
            return {
                "container_name": cname,
                "image": image,
                "port": port,
                "installed": False,
                "image_present": False,
                "status": "stopped",
                "is_active": False,
                "docker_available": False
            }

        cmd = ["docker", "inspect", "--format", "{{json .}}", cname]
        res = await cls.run_cmd(cmd, timeout=5.0)
        if res["success"] and res["stdout"]:
            try:
                data = json.loads(res["stdout"])
                state = data.get("State", {})
                running = bool(state.get("Running", False))
                actual_image = data.get("Config", {}).get("Image") or image
                return {
                    "container_name": cname,
                    "image": actual_image,
                    "port": port,
                    "installed": True,
                    "image_present": True,
                    "status": "running" if running else "stopped",
                    "is_active": running,
                    "docker_available": True
                }
            except Exception:
                pass

        img_res = await cls.run_cmd(["docker", "image", "inspect", image], timeout=4.0)
        return {
            "container_name": cname,
            "image": image,
            "port": port,
            "installed": False,
            "image_present": img_res.get("success", False),
            "status": "stopped",
            "is_active": False,
            "docker_available": True
        }

    @classmethod
    async def install_service_container(
        cls,
        service_name: str,
        version: str = "latest",
        task_id: Optional[str] = None,
        storage_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        from app.services.package_manager import PackageManagerService
        from app.services.storage_service import StorageService

        svc_key = service_name.lower()
        target = cls.STANDARD_SERVICE_CONTAINERS.get(svc_key)
        cname = target["container_name"] if target else f"crosspanel_{svc_key.replace('-', '_')}"
        base_image = target["image"] if target else f"{service_name}:latest"
        repo = base_image.split(":")[0]
        if version and version not in ("latest", "Latest"):
            image = f"{repo}:{version}"
        else:
            image = base_image

        is_docker = await cls.is_docker_running()
        if not is_docker:
            return {
                "success": False,
                "docker_available": False,
                "container_name": cname,
                "image": image,
                "requires_terminal": False,
                "message": "Docker daemon is not running or not installed. Start Docker or choose Native OS mode."
            }

        # Bind-mount persistent data volume onto real block storage / external HDD when configured
        volume_args: List[str] = []
        mounted_data_path = ""
        container_data_targets = {
            "mariadb": "/var/lib/mysql",
            "mysql": "/var/lib/mysql",
            "postgresql": "/var/lib/postgresql/data",
            "redis": "/data",
            "mongodb": "/data/db",
            "nginx": "/usr/share/nginx/html",
            "apache": "/usr/local/apache2/htdocs",
        }
        sw_root = StorageService.get_software_root(storage_path)
        has_custom_storage = bool(storage_path and storage_path.strip()) or (
            os.path.abspath(sw_root) != os.path.abspath(settings.DATA_DIR)
        )
        if has_custom_storage and svc_key in container_data_targets:
            host_data_dir = os.path.join(sw_root, "docker_data", svc_key)
            try:
                StorageService.ensure_directory_writable(host_data_dir, create=True)
                volume_args = ["-v", f"{host_data_dir}:{container_data_targets[svc_key]}"]
                mounted_data_path = host_data_dir.replace("\\", "/")
                PackageManagerService._emit_log(
                    task_id,
                    f"Mounting persistent storage volume: {mounted_data_path} -> {container_data_targets[svc_key]}",
                )
            except Exception as exc:
                return {
                    "success": False,
                    "docker_available": True,
                    "container_name": cname,
                    "image": image,
                    "requires_terminal": False,
                    "message": f"Cannot prepare storage path for Docker container: {exc}",
                }

        PackageManagerService._emit_log(task_id, f"$ docker pull {image}")
        PackageManagerService._emit_progress(task_id, 10)
        if task_id:
            pull_res = await PackageManagerService.run_exec(["docker", "pull", image], timeout=900.0, task_id=task_id)
        else:
            pull_res = await cls.run_cmd(["docker", "pull", image], timeout=900.0)
        if not pull_res["success"]:
            return {
                "success": False,
                "docker_available": True,
                "container_name": cname,
                "image": image,
                "requires_terminal": False,
                "output": pull_res["stderr"] or pull_res["stdout"],
                "message": f"Failed to pull Docker image {image}: {pull_res['stderr'] or pull_res['stdout']}"
            }

        # Remove existing container with same name if present so re-install uses new image/tag cleanly
        PackageManagerService._emit_progress(task_id, 80)
        PackageManagerService._emit_log(task_id, f"Starting container {cname} from {image}...")
        await cls.run_cmd(["docker", "rm", "-f", cname], timeout=15.0)
        base_args = target["args"][:-1] if target else ["-p", "80:80"]
        run_cmd = ["docker", "run", "-d", "--name", cname, "--restart", "always"] + volume_args + base_args + [image]
        if task_id:
            run_res = await PackageManagerService.run_exec(run_cmd, timeout=60.0, task_id=task_id)
        else:
            run_res = await cls.run_cmd(run_cmd, timeout=60.0)
        PackageManagerService._emit_progress(task_id, 100 if run_res["success"] else None)
        return {
            "success": run_res["success"],
            "docker_available": True,
            "container_name": cname,
            "image": image,
            "install_path": mounted_data_path,
            "requires_terminal": False,
            "output": run_res["stdout"] or run_res["stderr"],
            "message": (
                f"Docker container {cname} ({image}) installed and started"
                + (f" (data: {mounted_data_path})." if mounted_data_path else ".")
                if run_res["success"]
                else (run_res["stderr"] or run_res["stdout"] or "Failed to start container")
            )
        }

    @classmethod
    async def uninstall_service_container(cls, service_name: str, remove_image: bool = False) -> Dict[str, Any]:
        target = cls.STANDARD_SERVICE_CONTAINERS.get(service_name.lower())
        cname = target["container_name"] if target else f"crosspanel_{service_name.lower().replace('-', '_')}"
        image = target["image"] if target else f"{service_name}:latest"

        is_docker = await cls.is_docker_running()
        if not is_docker:
            return {
                "success": False,
                "docker_available": False,
                "container_name": cname,
                "message": "Docker daemon is not running or not installed."
            }

        rm_res = await cls.run_cmd(["docker", "rm", "-f", cname], timeout=30.0)
        if remove_image:
            await cls.run_cmd(["docker", "rmi", image], timeout=30.0)
        success = rm_res["success"] or "No such container" in rm_res.get("stderr", "")
        return {
            "success": success,
            "docker_available": True,
            "container_name": cname,
            "output": rm_res["stdout"] or rm_res["stderr"],
            "message": f"Docker container {cname} removed." if success else rm_res["stderr"]
        }

    @classmethod
    async def delete_compose_project(cls, app_name: str, container_id: Optional[str] = None) -> Dict[str, Any]:
        app_dir = os.path.join(settings.PROJECTS_DIR, app_name)
        is_docker = await cls.is_docker_running()
        messages: List[str] = []
        if is_docker:
            compose_file = os.path.join(app_dir, "docker-compose.yml")
            if os.path.isfile(compose_file):
                res = await cls.run_cmd(["docker", "compose", "down", "-v", "--remove-orphans"], cwd=app_dir, timeout=60.0)
                if res["success"]:
                    messages.append("Compose stack torn down.")
            if container_id:
                await cls.run_cmd(["docker", "rm", "-f", container_id], timeout=20.0)
            await cls.run_cmd(["docker", "rm", "-f", f"crosspanel_{app_name}"], timeout=20.0)
        if os.path.isdir(app_dir):
            shutil.rmtree(app_dir, ignore_errors=True)
            messages.append(f"Removed {app_dir}.")
        return {
            "success": True,
            "message": " ".join(messages) or f"Removed {app_name}."
        }

    @classmethod
    async def start_service_container(cls, service_name: str) -> Dict[str, Any]:
        target = cls.STANDARD_SERVICE_CONTAINERS.get(service_name.lower())
        cname = target["container_name"] if target else f"crosspanel_{service_name.lower().replace('-', '_')}"
        is_docker = await cls.is_docker_running()
        if not is_docker:
            return {
                "success": False,
                "message": "Docker daemon is not running or not installed.",
                "container_name": cname
            }

        check_cmd = ["docker", "ps", "-a", "--filter", f"name=^{cname}$", "--format", "{{.Names}}"]
        check_res = await cls.run_cmd(check_cmd, timeout=6.0)
        if check_res["success"] and cname in check_res["stdout"].splitlines():
            start_res = await cls.run_cmd(["docker", "start", cname], timeout=30.0)
            return {
                "success": start_res["success"],
                "message": f"Container {cname} started." if start_res["success"] else start_res["stderr"],
                "container_name": cname
            }
        return await cls.install_service_container(service_name)

    @classmethod
    async def stop_service_container(cls, service_name: str) -> Dict[str, Any]:
        target = cls.STANDARD_SERVICE_CONTAINERS.get(service_name.lower())
        cname = target["container_name"] if target else f"crosspanel_{service_name.lower().replace('-', '_')}"
        is_docker = await cls.is_docker_running()
        if not is_docker:
            return {"success": False, "message": "Docker daemon is not running or not installed."}
        return await cls.stop_container(cname)

    @classmethod
    async def restart_service_container(cls, service_name: str) -> Dict[str, Any]:
        target = cls.STANDARD_SERVICE_CONTAINERS.get(service_name.lower())
        cname = target["container_name"] if target else f"crosspanel_{service_name.lower().replace('-', '_')}"
        is_docker = await cls.is_docker_running()
        if not is_docker:
            return {"success": False, "message": "Docker daemon is not running or not installed."}
        check_res = await cls.run_cmd(["docker", "ps", "-a", "--filter", f"name=^{cname}$", "--format", "{{.Names}}"], timeout=6.0)
        if check_res["success"] and cname in check_res["stdout"].splitlines():
            return await cls.restart_container(cname)
        return await cls.install_service_container(service_name)
