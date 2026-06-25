import type { NextApiRequest, NextApiResponse } from 'next'

interface PmcSummaryResponse {
  result: {
    uids: string[]
    [uid: string]: {
      articleids?: { idtype?: string | null, value?: string | null }[]
      pubdate?: string | null
      title?: string | null
    } | string[]
  }
}

interface PmcInfoRow {
  __typename: 'PmcInfo'
  doi: string | null
  pmcid: string
  title: string | null
  yr: number | null
}

async function fetchPmcMetadata(pmcids: string[]) {
  const rows = await Promise.all(
    Array.from({ length: Math.ceil(pmcids.length / 250) }, (_, index) => pmcids.slice(index * 250, (index + 1) * 250))
      .filter(chunk => chunk.length > 0)
      .map(async chunk => {
        const ids = chunk.map(pmcid => pmcid.replace(/^PMC/, '')).join(',')
        const res = await fetch(`https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=pmc&retmode=json&id=${ids}`)
        if (!res.ok) {
          throw new Error(`Failed to fetch PMC metadata: ${res.status}`)
        }
        const data: PmcSummaryResponse = await res.json()
        return data.result.uids.flatMap(uid => {
          const summary = data.result[uid]
          if (!summary || Array.isArray(summary)) return []
          const pmcid = summary.articleids?.find(articleId => articleId?.idtype === 'pmcid')?.value ?? `PMC${uid}`
          const year = /\b(\d{4})\b/.exec(summary.pubdate ?? '')?.[1]
          return [{
            __typename: 'PmcInfo' as const,
            doi: summary.articleids?.find(articleId => articleId?.idtype === 'doi')?.value ?? null,
            pmcid,
            title: summary.title ?? null,
            yr: year ? Number(year) : null,
          }]
        })
      })
  )
  return rows.flat()
}

export default async function handler(req: NextApiRequest, res: NextApiResponse<{ nodes: PmcInfoRow[] } | { error: string }>) {
  if (req.method !== 'POST') {
    res.setHeader('Allow', 'POST')
    return res.status(405).json({ error: 'Method not allowed' })
  }

  const requestedPmcids: unknown[] = Array.isArray(req.body?.pmcids) ? req.body.pmcids : []
  const pmcids = requestedPmcids.filter((pmcid): pmcid is string => typeof pmcid === 'string' && pmcid.length > 0)

  if (pmcids.length === 0) {
    return res.status(200).json({ nodes: [] })
  }

  try {
    const nodes = await fetchPmcMetadata(Array.from(new Set(pmcids)))
    res.setHeader('Cache-Control', 'public, s-maxage=86400, stale-while-revalidate=86400')
    return res.status(200).json({ nodes })
  }
  catch (e) {
    const error = e instanceof Error ? e.message : 'Failed to fetch PMC metadata'
    return res.status(502).json({ error })
  }
}
