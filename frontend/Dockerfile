FROM node:20-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

# Tiny "artifact" image: Caddy mounts /dist via a named volume populated from this image.
FROM busybox:1.36 AS dist
COPY --from=build /app/dist /dist
CMD ["sh", "-c", "echo 'frontend dist baked at /dist' && tail -f /dev/null"]
