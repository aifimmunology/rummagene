import os
import time
import df2pg
from tqdm import tqdm
from pathlib import Path
from helper.cli import cli

def ensure_gene_info(organism='Mammalia/Homo_sapiens'):
  import requests
  gene_info_path = Path('data') / f"{organism}.gene_info.gz"
  if not gene_info_path.exists():
    gene_info_path.parent.mkdir(exist_ok=True, parents=True)
    response = requests.get(
      f"https://ftp.ncbi.nlm.nih.gov/gene/DATA/GENE_INFO/{organism}.gene_info.gz",
      timeout=120,
    )
    response.raise_for_status()
    gene_info_path.write_bytes(response.content)
  return gene_info_path

def try_fetch_json(url, params, tries=3):
  import requests
  import traceback
  for attempt in range(tries):
    try:
      response = requests.get(url, params=params, timeout=60)
      response.raise_for_status()
      return response.json()
    except KeyboardInterrupt:
      raise
    except:
      traceback.print_exc()
      if attempt == tries - 1:
        raise
      time.sleep(min(30, 2 ** attempt))

def ensure_gene_summary(gene_ids, chunk_size=100):
  # Primary credit to https://www.biostars.org/p/2144/
  # I modified it to:
  #  1. work with python3
  #  2. use the ncbi ftp gene_info file as input
  #  3. try again if API returns an error
  import numpy as np
  import pandas as pd

  gene_summary_path = Path('data/Homo_sapiens.gene_summary.tsv')
  gene_summary_path.parent.mkdir(exist_ok=True, parents=True)
  gene_ids = np.asarray(list(gene_ids))
  write_header = not gene_summary_path.exists()
  if gene_summary_path.exists():
    results = pd.read_csv(gene_summary_path, sep='\t')
    gene_ids = np.setdiff1d(gene_ids, results['GeneID'].unique())
  #
  for i in tqdm(range(0, len(gene_ids), chunk_size), desc='Fetching gene summaries...'):
    chunk_genes = gene_ids[i:min(i+chunk_size, len(gene_ids))]
    gids = ','.join([str(s) for s in chunk_genes])
    params = {
      'db': 'gene',
      'id': gids,
      'retmode': 'json',
      'tool': 'rummagene',
      'email': os.getenv('EMAIL', ''),
    }
    if os.getenv('API_KEY'):
      params['api_key'] = os.environ['API_KEY']
    data = try_fetch_json(
      'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi',
      params,
      3,
    )
    result = []
    for g in chunk_genes:
      result.append([g, data['result'][str(g)]['summary'] if str(g) in data['result'] else ''])
    pd.DataFrame(result, columns=['GeneID', 'summary']).to_csv(
      gene_summary_path,
      index=False,
      mode='a',
      sep='\t',
      header=(write_header and i == 0),
    )
    time.sleep(0.34 if not os.getenv('API_KEY') else 0.11)
  return gene_summary_path

def ensure_gene_info_complete():
  gene_info_complete_path = Path('data/Homo_sapiens.gene_info.complete.tsv')
  if not gene_info_complete_path.exists():
    import pandas as pd
    #
    df = pd.read_csv(ensure_gene_info(), sep='\t', compression='gzip')
    df_summary = pd.read_csv(ensure_gene_summary(df['GeneID'].unique()), sep='\t')
    #
    df = df.dropna(subset=['GeneID'])
    df['GeneID'] = df['GeneID'].astype(str)
    df_summary = df_summary.dropna(subset=['GeneID'])
    df_summary['GeneID'] = df_summary['GeneID'].astype(str)
    #
    df_out = pd.merge(
      left=df,
      left_on='GeneID',
      right=df_summary,
      right_on='GeneID',
      how='left',
    )
    df_out.to_csv(gene_info_complete_path, sep='\t')
  #
  return gene_info_complete_path

def import_gene_info(plpy):
  import pandas as pd
  genes_without_info = [
    row['symbol']
    for row in plpy.cursor('''
      select symbol
      from app_public_v2.gene
      where description is null or summary is null
    ''', tuple())
  ]
  if not genes_without_info:
    return

  gene_info = pd.read_csv(ensure_gene_info(), sep='\t', compression='gzip')
  exact = gene_info[gene_info['Symbol'].isin(genes_without_info)].copy()
  exact = exact.drop_duplicates(subset='Symbol')
  exact['db_symbol'] = exact['Symbol']

  unresolved = set(genes_without_info) - set(exact['db_symbol'])
  aliases = gene_info[['GeneID', 'description', 'Synonyms']].dropna(subset=['Synonyms']).copy()
  aliases['db_symbol'] = aliases['Synonyms'].str.split('|')
  aliases = aliases.explode('db_symbol')
  aliases = aliases[aliases['db_symbol'].isin(unresolved)]
  alias_counts = aliases['db_symbol'].value_counts()
  unambiguous_aliases = set(alias_counts[alias_counts == 1].index)
  aliases = aliases[aliases['db_symbol'].isin(unambiguous_aliases)]

  df = pd.concat(
    [
      exact[['GeneID', 'description', 'db_symbol']],
      aliases[['GeneID', 'description', 'db_symbol']],
    ],
    ignore_index=True,
  ).drop_duplicates(subset='db_symbol')
  if df.empty:
    return

  df_summary = pd.read_csv(ensure_gene_summary(df['GeneID'].unique()), sep='\t')
  df_summary = df_summary.dropna(subset=['GeneID'])
  df_summary['GeneID'] = df_summary['GeneID'].astype(str)
  df['GeneID'] = df['GeneID'].astype(str)
  df = pd.merge(df, df_summary, on='GeneID', how='left')
  df = df.set_index('db_symbol')[['GeneID', 'description', 'summary']]

  if df.shape[0] > 0:
    df2pg.copy_from_records(
      con=plpy.conn,
      table='app_public_v2.gene',
      columns=('symbol', 'ncbi_gene_id', 'description', 'summary'),
      records=tqdm((
          dict(
            symbol=symbol,
            ncbi_gene_id=row['GeneID'],
            description=row['description'],
            summary=row['summary'],
          )
          for symbol, row in df.iterrows()
        ),
        total=df.shape[0],
        desc='Inserting gene info'
      ),
      on=dict(
        conflict=('symbol',),
        update=True,
      ),
    )

@cli.command()
def ingest_gene_info():
  from helper.plpy import plpy
  try:
    import_gene_info(plpy)
  except:
    plpy.conn.rollback()
    raise
  else:
    plpy.conn.commit()
