import traceback
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from tqdm import tqdm
from helper.cli import cli
import df2pg


def _article_id(article_ids, idtype):
  for article_id in article_ids or []:
    if article_id.get('idtype') == idtype:
      return article_id.get('value')


def _publication_year(summary):
  match = re.search(r'\b(19|20)\d{2}\b', summary.get('pubdate') or '')
  return int(match.group(0)) if match else None


def _fetch_pmc_batch(pmcids):
  import requests

  ids_string = ",".join(re.sub(r"^PMC(\d+)$", r"\1", pmcid) for pmcid in pmcids)
  params = {
    'db': 'pmc',
    'retmode': 'json',
    'id': ids_string,
    'tool': 'rummagene',
    'email': os.getenv('EMAIL', ''),
  }
  if os.getenv('API_KEY'):
    params['api_key'] = os.environ['API_KEY']
  for attempt in range(10):
    try:
      response = requests.get(
        'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi',
        params=params,
        timeout=60,
      )
      response.raise_for_status()
      ids_info = response.json()
      records = []
      for uid in ids_info.get('result', {}).get('uids', []):
        summary = ids_info['result'].get(uid, {})
        pmcid = _article_id(summary.get('articleids'), 'pmcid') or f"PMC{uid}"
        title = summary.get('title')
        if title:
          records.append(dict(
            pmcid=pmcid,
            yr=_publication_year(summary),
            doi=_article_id(summary.get('articleids'), 'doi'),
            title=title,
          ))
      return records
    except KeyboardInterrupt:
      raise
    except Exception:
      traceback.print_exc()
      if attempt == 9:
        raise RuntimeError('Error connecting to E-utilities API after 10 attempts')
      print('Error resolving info. Retrying...')
      time.sleep(min(30, 2 ** attempt))

def import_paper_info(plpy):
  # find subset to add info to
  to_ingest = [
    r['pmc']
    for r in plpy.cursor(
      '''
        select pmc
        from app_public_v2.pmc
        where pmc not in (
          select pmcid
          from app_public_v2.pmc_info
        )
      '''
    )
  ]

  if not to_ingest:
    return

  records = []
  batches = [to_ingest[i:i+250] for i in range(0, len(to_ingest), 250)]
  with ThreadPoolExecutor(max_workers=3) as executor:
    for batch_records in tqdm(
      executor.map(_fetch_pmc_batch, batches),
      total=len(batches),
      desc='Pulling titles...',
    ):
      records.extend(batch_records)

  if records:
    df2pg.copy_from_records(
      con=plpy.conn,
      table='app_public_v2.pmc_info',
      columns=('pmcid', 'yr', 'doi', 'title'),
      records=tqdm(records, total=len(records), desc='Inserting PMC info..')
    )

@cli.command()
def ingest_paper_info():
  from helper.plpy import plpy
  try:
    import_paper_info(plpy)
  except:
    plpy.conn.rollback()
    raise
  else:
    plpy.conn.commit()
