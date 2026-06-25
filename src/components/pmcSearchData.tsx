'use client'
import React from 'react'
import { GetPmcInfoByIdsDocument, GetPmcInfoByIdsQuery } from '@/graphql';
import { useSuspenseQuery } from '@apollo/client';
import PmcTable from './pmcTable';

interface PmcInfoRow {
  __typename: 'PmcInfo'
  doi: string | null
  pmcid: string
  title: string | null
  yr: number | null
}

async function fetchPmcMetadata(pmcids: string[]) {
  const res = await fetch('/api/pmc-info', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ pmcids }),
  })
  if (!res.ok) {
    throw new Error(`Failed to fetch PMC metadata: ${res.status}`)
  }
  const data: { nodes?: PmcInfoRow[] } = await res.json()
  return data.nodes ?? []
}

export default function PmcSearchData({ pmc_terms, pmcs, gene_set_ids}: 
  { pmc_terms?: Map<string, string[]>, pmcs?: (string | null | undefined)[], gene_set_ids?: Map<string, string[]>}) {
  const dedupedPmcs = React.useMemo(
    () => Array.from(new Set(pmcs?.filter((pmc): pmc is string => typeof pmc === 'string' && pmc.length > 0) ?? [])),
    [pmcs]
  )
  const { data: pmcMeta } = useSuspenseQuery<GetPmcInfoByIdsQuery>(GetPmcInfoByIdsDocument, {
    variables: { pmcids: dedupedPmcs },
  })

  const pmcMetaById = React.useMemo(() => new Map(
    pmcMeta.getPmcInfoByIds?.nodes
      ?.filter((node): node is NonNullable<typeof node> => !!node?.pmcid)
      .map(node => [node.pmcid, node])
  ), [pmcMeta])

  const missingPmcs = React.useMemo(
    () => dedupedPmcs.filter(pmcid => {
      const row = pmcMetaById.get(pmcid)
      return !row || !row.title || row.yr == null
    }),
    [dedupedPmcs, pmcMetaById]
  )

  const [fallbackPmcMetaById, setFallbackPmcMetaById] = React.useState(new Map<string, PmcInfoRow>())

  React.useEffect(() => {
    let cancelled = false
    if (missingPmcs.length === 0) {
      setFallbackPmcMetaById(new Map())
      return
    }
    fetchPmcMetadata(missingPmcs)
      .then(rows => {
        if (cancelled) return
        setFallbackPmcMetaById(new Map(rows.map(row => [row.pmcid, row])))
      })
      .catch(() => {
        if (cancelled) return
        setFallbackPmcMetaById(new Map())
      })
    return () => {
      cancelled = true
    }
  }, [missingPmcs])

  const data = React.useMemo(() => {
    return dedupedPmcs.map(pmcid => {
      const dbRow = pmcMetaById.get(pmcid)
      const fallbackRow = fallbackPmcMetaById.get(pmcid)
      return {
        __typename: 'PmcInfo' as const,
        doi: dbRow?.doi ?? fallbackRow?.doi ?? null,
        pmcid,
        title: dbRow?.title ?? fallbackRow?.title ?? null,
        yr: dbRow?.yr ?? fallbackRow?.yr ?? null,
      }
    })
  }, [dedupedPmcs, fallbackPmcMetaById, pmcMetaById])

  if (data.length < 1) return <></>

  return (
    <>
      <PmcTable data={data} terms={pmc_terms} gene_set_ids={gene_set_ids}></PmcTable>
    </>
  )
}
