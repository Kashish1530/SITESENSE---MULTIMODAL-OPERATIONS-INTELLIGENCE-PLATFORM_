# Stage 1: Build React + Vite production bundle
FROM node:20-alpine AS builder

WORKDIR /workspace

# Install workspace root + frontend package manifests (frontend references "sitesense-workspace": "file:..")
COPY package.json ./package.json
COPY frontend/package.json frontend/package-lock.json ./frontend/
WORKDIR /workspace/frontend
RUN npm ci

# Copy frontend source and compile production bundle
COPY frontend /workspace/frontend
ARG VITE_API_BASE_URL=/api/v1
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
RUN npm run build

# Stage 2: Serve static SPA + reverse proxy /api/ and /docs via Nginx
FROM nginx:1.27-alpine

COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /workspace/frontend/dist /usr/share/nginx/html

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
