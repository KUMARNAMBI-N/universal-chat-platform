FROM node:20-alpine AS builder

WORKDIR /app

COPY frontend/package.json ./
COPY frontend/apps/admin-portal/package.json ./apps/admin-portal/
COPY frontend/packages/ui/package.json ./packages/ui/
COPY frontend/packages/api-client/package.json ./packages/api-client/
COPY frontend/packages/auth/package.json ./packages/auth/
COPY frontend/packages/shared/package.json ./packages/shared/
COPY frontend/packages/form-builder/package.json ./packages/form-builder/

RUN npm install

COPY frontend ./

RUN npm run build

FROM nginx:1.27-alpine AS runtime

COPY --from=builder /app/apps/admin-portal/dist /usr/share/nginx/html
RUN printf 'server {\n  listen 80;\n  root /usr/share/nginx/html;\n  index index.html;\n  location / {\n    try_files $uri $uri/ /index.html;\n  }\n}\n' > /etc/nginx/conf.d/default.conf

EXPOSE 80
