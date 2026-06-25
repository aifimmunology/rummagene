/** @type {import('next').NextConfig} */
const nextConfig = {
  experimental: {
    serverActions: true,
  },
  async rewrites() {
    return {
      beforeFiles: [
        {
          source: '/latest.gmt',
          destination: '/api/download.gmt',
        },
      ],
      afterFiles: [
        {
          source: '/graphql',
          destination: '/api/graphql',
        },
        {
          source: '/graphiql',
          destination: '/api/graphiql',
        },
      ],
    }
  },
}

module.exports = nextConfig
