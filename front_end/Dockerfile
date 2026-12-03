FROM node:20-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm install
COPY . .
RUN npm run build

FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
# dans nginx.conf, remplacer 127.0.0.1:8000 par api:8000 si le front est un conteneur séparé
COPY nginx.conf /etc/nginx/conf.d/default.conf