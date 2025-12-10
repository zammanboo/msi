#!/usr/bin/env python3
"""
OpenSearch에서 powerUsage 데이터를 가져와서 CSV 파일로 변환하는 스크립트
가로: hostname, 세로: 1분 단위 시간
"""

import os
import sys
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from opensearchpy import OpenSearch
import pandas as pd
from typing import List, Dict, Any, Optional


def parse_opensearch_url(url: str) -> tuple[str, int, bool]:
    """
    OpenSearch URL을 파싱하여 host, port, use_ssl 반환
    
    Args:
        url: OpenSearch URL (예: http://host:port 또는 https://host:port)
    
    Returns:
        (host, port, use_ssl) 튜플
    """
    parsed = urlparse(url)
    host = parsed.hostname or 'localhost'
    port = parsed.port or (443 if parsed.scheme == 'https' else 9200)
    use_ssl = parsed.scheme == 'https'
    return host, port, use_ssl


def create_opensearch_client(
    url: str = None,
    host: str = None,
    port: int = 9200,
    username: str = None,
    password: str = None,
    use_ssl: bool = None,
    verify_certs: bool = True
) -> OpenSearch:
    """
    OpenSearch 클라이언트 생성
    
    Args:
        url: OpenSearch URL (예: http://host:port) - 이 값이 있으면 host, port, use_ssl을 덮어씀
        host: OpenSearch 호스트 주소 (기본값: 환경변수 OPENSEARCH_HOST 또는 'localhost')
        port: OpenSearch 포트 (기본값: 9200)
        username: 사용자명 (기본값: 환경변수 OPENSEARCH_USERNAME)
        password: 비밀번호 (기본값: 환경변수 OPENSEARCH_PASSWORD)
        use_ssl: SSL 사용 여부 (None이면 URL에서 자동 판단)
        verify_certs: 인증서 검증 여부
    
    Returns:
        OpenSearch 클라이언트 인스턴스
    """
    if url:
        host, port, use_ssl_from_url = parse_opensearch_url(url)
        if use_ssl is None:
            use_ssl = use_ssl_from_url
    else:
        host = host or os.getenv('OPENSEARCH_HOST', 'localhost')
        if use_ssl is None:
            use_ssl = True
    
    username = username or os.getenv('OPENSEARCH_USERNAME')
    password = password or os.getenv('OPENSEARCH_PASSWORD')
    
    auth = None
    if username and password:
        auth = (username, password)
    
    client = OpenSearch(
        hosts=[{'host': host, 'port': port}],
        http_auth=auth,
        use_ssl=use_ssl,
        verify_certs=verify_certs,
        ssl_show_warn=False
    )
    
    return client


def get_date_based_indices(
    index_pattern: str,
    start_time: datetime,
    end_time: datetime
) -> List[str]:
    """
    날짜 기반 인덱스 패턴에서 시간 범위에 해당하는 인덱스 목록 생성
    
    Args:
        index_pattern: 인덱스 패턴 (예: 'gpuaas-monitoring*' 또는 'gpuaas-monitoring-YYYY-MM-DD')
        start_time: 시작 시간
        end_time: 종료 시간
    
    Returns:
        인덱스 이름 리스트
    """
    indices = []
    current_date = start_time.date()
    end_date = end_time.date()
    
    # 패턴에서 날짜 부분 찾기
    if '*' in index_pattern:
        # 와일드카드가 있는 경우: gpuaas-monitoring* -> gpuaas-monitoring-2024-01-01
        base_pattern = index_pattern.replace('*', '')
    elif index_pattern.endswith('-YYYY-MM-DD') or index_pattern.endswith('-yyyy-MM-dd'):
        # 템플릿 형식인 경우
        base_pattern = index_pattern.replace('-YYYY-MM-DD', '').replace('-yyyy-MM-dd', '')
    else:
        # 이미 날짜가 포함된 패턴인지 확인
        # gpuaas-monitoring-2024-01-01 형식인 경우
        parts = index_pattern.rsplit('-', 3)
        if len(parts) >= 4:
            try:
                # 마지막 3개가 날짜인지 확인
                datetime.strptime('-'.join(parts[-3:]), '%Y-%m-%d')
                base_pattern = '-'.join(parts[:-3])
            except ValueError:
                base_pattern = index_pattern
        else:
            base_pattern = index_pattern
    
    # 날짜 범위에 해당하는 모든 인덱스 생성
    while current_date <= end_date:
        date_str = current_date.strftime('%Y-%m-%d')
        indices.append(f"{base_pattern}-{date_str}")
        current_date += timedelta(days=1)
    
    return indices


def fetch_usage_data(
    client: OpenSearch,
    index: str,
    start_time: datetime,
    end_time: datetime,
    time_field: str = '@timestamp',
    hostnames: List[str] = None,
    hostname_pattern: str = None,
    term: str = 'powerUsage'
) -> List[Dict[str, Any]]:
    """
    OpenSearch에서 gpu.powerUsage 데이터 조회 (1분 단위로 집계)
    
    Args:
        client: OpenSearch 클라이언트
        index: 인덱스 이름 (와일드카드 지원: gpuaas-monitoring*)
        start_time: 시작 시간
        end_time: 종료 시간
        time_field: 시간 필드명 (기본값: '@timestamp')
        hostnames: 필터링할 hostname 리스트 (None이면 모든 hostname)
        hostname_pattern: hostname 와일드카드 패턴 (예: "host-*")
        term: 필드 이름 (기본값: 'powerUsage')
    Returns:
        조회된 문서 리스트
    """

    # 시간을 UTC로 변환 (Java 코드와 동일하게)
    # start_time과 end_time이 timezone-aware가 아니면 UTC로 가정
    if start_time.tzinfo is None:
        start_time = start_time.replace(tzinfo=timezone.utc)
    if end_time.tzinfo is None:
        end_time = end_time.replace(tzinfo=timezone.utc)
    
    # UTC로 변환
    start_time_utc = start_time.astimezone(timezone.utc)
    end_time_utc = end_time.astimezone(timezone.utc)
    
    must_clauses = [
        {
            "range": {
                time_field: {
                    "gte": start_time_utc.isoformat(),
                    "lte": end_time_utc.isoformat()
                }
            }
        }
    ]
    
    # hostname 필터 추가
    if hostnames:
        # 특정 hostname 리스트 (Java 코드와 동일하게 hostname.keyword 사용)
        print(f"  Hostname 필터: {len(hostnames)}개 ({', '.join(hostnames[:5])}{'...' if len(hostnames) > 5 else ''})")
        must_clauses.append({
            "terms": {
                "hostname.keyword": hostnames
            }
        })
    elif hostname_pattern:
        # 와일드카드 패턴
        print(f"  Hostname 패턴: {hostname_pattern}")
        must_clauses.append({
            "wildcard": {
                "hostname": hostname_pattern
            }
        })
    
    query = {
        "query": {
            "bool": {
                "must": must_clauses
            }
        },
        "size": 0,  # 문서는 필요 없고 집계만 필요
        "aggs": {
            "page": {
                "composite": {
                    "size": 10000,
                    "sources": [
                    { 
                        "host": { 
                            "terms": { 
                                "field": "hostname.keyword"
                            }
                        }
                    },
                    { 
                        "minute": { 
                        "date_histogram": { 
                            "field": "@timestamp",
                            "fixed_interval": "1m",
                            "time_zone": "+09:00"
                        }
                        }
                    }
                    ]
                },
                "aggs": {
                    "avg_power_usage": { 
                        "avg": { 
                            "field": f"gpu.{term}"
                        }
                    }
                }
            }
        }
    }
    
    
    all_docs = []
    
    # 와일드카드가 포함된 인덱스인 경우 직접 사용, 아니면 날짜 기반 인덱스 목록 생성
    if '*' in index:
        # 와일드카드 패턴 사용
        search_index = index
    else:
        # 날짜 기반 인덱스 목록 생성
        indices = get_date_based_indices(index, start_time, end_time)
        search_index = ','.join(indices)
        print(f"  조회할 인덱스: {len(indices)}개")
    
    try:
        # Composite aggregation은 pagination을 지원하므로 모든 페이지를 가져옴
        after_key = None
        
        while True:
            # after_key가 있으면 다음 페이지 쿼리에 추가 (Java 코드와 동일하게)
            if after_key:
                query['aggs']['page']['composite']['after'] = after_key
            
            response = client.search(
                index=search_index,
                body=query
            )
            
            # Composite aggregation 결과를 문서 형태로 변환
            if 'aggregations' in response and 'page' in response['aggregations']:
                page_agg = response['aggregations']['page']
                buckets = page_agg.get('buckets', [])
                
                for bucket in buckets:
                    key = bucket.get('key', {})
                    hostname = key.get('host')
                    minute_timestamp = key.get('minute')  # epoch millis (UTC)
                    avg_power_agg = bucket.get('avg_power_usage', {})
                    avg_power = avg_power_agg.get('value')
                    
                    # hostname과 timestamp는 필수, avg_power는 None일 수 있음 (데이터가 없는 경우)
                    if hostname is not None and minute_timestamp is not None:
                        # Java 코드와 동일: epoch millis를 KST(+09:00)로 변환
                        try:
                            # minute_timestamp는 epoch millis (UTC)
                            if isinstance(minute_timestamp, (int, float)):
                                # UTC epoch millis를 KST로 변환
                                timestamp_utc = datetime.fromtimestamp(minute_timestamp / 1000, tz=timezone.utc)
                                timestamp_kst = timestamp_utc.astimezone(timezone(timedelta(hours=9)))
                            else:
                                # 문자열인 경우 파싱
                                timestamp_str = str(minute_timestamp)
                                if 'Z' in timestamp_str:
                                    timestamp_utc = datetime.fromisoformat(timestamp_str.replace('Z', '+00:00'))
                                else:
                                    timestamp_utc = datetime.fromisoformat(timestamp_str)
                                timestamp_kst = timestamp_utc.astimezone(timezone(timedelta(hours=9)))
                        except Exception as e:
                            print(f"경고: 시간 파싱 실패 - {minute_timestamp}, 에러: {e}")
                            continue
                        
                        # avg_power가 None이면 0으로 설정 (데이터가 없는 경우)
                        # 소수점 둘째자리로 반올림
                        power_value = round(avg_power if avg_power is not None else 0.0, 2)
                        
                        all_docs.append({
                            '_source': {
                                'hostname': hostname,
                                time_field: timestamp_kst.isoformat(),
                                f'gpu.{term}': power_value
                            }
                        })
                
                # 다음 페이지가 있는지 확인 (Java 코드와 동일하게)
                after_key = page_agg.get('after_key')
                if not after_key:
                    break
            else:
                break
    except Exception as e:
        # 인덱스가 존재하지 않을 수 있으므로 에러 메시지 개선
        if 'index_not_found_exception' in str(e).lower() or 'no such index' in str(e).lower():
            print(f"경고: 일부 인덱스가 존재하지 않을 수 있습니다: {e}")
            # 빈 결과 반환
            return []
        else:
            raise
    
    return all_docs


def process_data_to_pivot(docs: List[Dict[str, Any]], time_field: str = '@timestamp', term: str = 'powerUsage') -> pd.DataFrame:
    """
    문서 리스트를 피벗 테이블 형태로 변환
    gpu.powerUsage 값을 1분 단위로 집계하여 hostname별로 정리
    
    Args:
        docs: OpenSearch에서 가져온 문서 리스트
        time_field: 시간 필드명
    
    Returns:
        피벗 테이블 DataFrame (행: 시간, 열: hostname)
    """
    data = []
    
    for doc in docs:
        source = doc['_source']
        # print (source)
        timestamp = source.get(time_field)
        hostname = source.get('hostname')
        power_usage = source.get(f'gpu.{term}')
        
        if timestamp and hostname is not None and power_usage is not None:
            # 시간을 1분 단위로 반올림
            if isinstance(timestamp, str):
                dt = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
            else:
                dt = timestamp
            
            # 1분 단위로 반올림
            rounded_time = dt.replace(second=0, microsecond=0)
            
            data.append({
                'timestamp': rounded_time,
                'hostname': str(hostname),
                term: round(float(power_usage), 2)
            })
    
    if not data:
        print("경고: 조회된 데이터가 없습니다.")
        return pd.DataFrame()
    
    df = pd.DataFrame(data)
    
    # 같은 시간, 같은 hostname에 대해 평균값 사용 (중복 처리)
    df_grouped = df.groupby(['timestamp', 'hostname'])[term].mean().reset_index()
    
    # 피벗 테이블 생성: 행=시간, 열=hostname
    pivot_df = df_grouped.pivot_table(
        index='timestamp',
        columns='hostname',
        values=term,
        aggfunc='mean'
    )
    
    # 인덱스를 컬럼으로 변환하고 시간을 문자열로 포맷팅
    pivot_df.reset_index(inplace=True)
    pivot_df['timestamp'] = pivot_df['timestamp'].dt.strftime('%Y-%m-%d %H:%M:%S')
    pivot_df.set_index('timestamp', inplace=True)
    
    # 모든 숫자 컬럼을 소수점 둘째자리로 반올림
    numeric_columns = pivot_df.select_dtypes(include=['float64', 'float32', 'int64', 'int32']).columns
    pivot_df[numeric_columns] = pivot_df[numeric_columns].round(2)
    
    return pivot_df


def save_to_csv(df: pd.DataFrame, output_file: str = 'powerUsage.csv'):
    """
    DataFrame을 CSV 파일로 저장
    
    Args:
        df: 저장할 DataFrame
        output_file: 출력 파일 경로
    """
    df.to_csv(output_file, encoding='utf-8-sig')
    print(f"CSV 파일이 저장되었습니다: {output_file}")
    print(f"총 {len(df)}개의 시간 행, {len(df.columns)}개의 hostname 열")


def main():
    """
    메인 함수
    """
    import argparse
    
    parser = argparse.ArgumentParser(description='OpenSearch에서 powerUsage 데이터를 CSV로 변환')
    parser.add_argument('--url', default=None, help='OpenSearch URL (예: http://host:port) - 이 옵션이 있으면 --host, --port, --no-ssl을 덮어씀')
    parser.add_argument('--index', '-i', required=True, help='OpenSearch 인덱스 이름 (와일드카드 지원: gpuaas-monitoring*)')
    parser.add_argument('--host', default=None, help='OpenSearch 호스트 (기본값: 환경변수 OPENSEARCH_HOST 또는 localhost)')
    parser.add_argument('--port', type=int, default=9200, help='OpenSearch 포트 (기본값: 9200)')
    parser.add_argument('--username', '-u', default=None, help='사용자명 (기본값: 환경변수 OPENSEARCH_USERNAME)')
    parser.add_argument('--password', '-p', default=None, help='비밀번호 (기본값: 환경변수 OPENSEARCH_PASSWORD)')
    parser.add_argument('--start-time', '-s', required=True, help='시작 시간 (ISO 형식: 2024-01-01T00:00:00)')
    parser.add_argument('--end-time', '-e', required=True, help='종료 시간 (ISO 형식: 2024-01-01T23:59:59)')
    parser.add_argument('--output', '-o', default='powerUsage.csv', help='출력 CSV 파일 경로 (기본값: powerUsage.csv)')
    parser.add_argument('--time-field', default='@timestamp', help='시간 필드명 (기본값: @timestamp)')
    parser.add_argument('--hostnames', default=None, help='필터링할 hostname 리스트 (쉼표로 구분, 예: host1,host2,host3)')
    parser.add_argument('--hostname-pattern', default=None, help='hostname 와일드카드 패턴 (예: host-* 또는 *-gpu)')
    parser.add_argument('--hostname-type', default='all', help='hostname 타입 (all, lg, upstage)')
    parser.add_argument('--no-ssl', action='store_true', help='SSL 비활성화')
    parser.add_argument('--no-verify', action='store_true', help='인증서 검증 비활성화')
    parser.add_argument('--term', default='powerUsage', help='필드 이름 (기본값: powerUsage)')
    args = parser.parse_args()
    
    # 시간 파싱 (입력 시간은 KST로 해석)
    try:
        # 입력 시간 파싱
        start_time_str = args.start_time.replace('Z', '+00:00')
        end_time_str = args.end_time.replace('Z', '+00:00')
        
        # timezone 정보가 없으면 KST로 가정
        kst = timezone(timedelta(hours=9))
        
        try:
            start_time = datetime.fromisoformat(start_time_str)
            end_time = datetime.fromisoformat(end_time_str)
        except ValueError:
            # ISO 형식이 아닌 경우 직접 파싱 시도
            start_time = datetime.strptime(args.start_time, '%Y-%m-%dT%H:%M:%S')
            end_time = datetime.strptime(args.end_time, '%Y-%m-%dT%H:%M:%S')
        
        # timezone 정보가 없으면 KST로 설정
        if start_time.tzinfo is None:
            start_time = start_time.replace(tzinfo=kst)
        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=kst)
        
        # KST를 UTC로 변환 (데이터는 UTC로 저장되어 있으므로)
        start_time_utc = start_time.astimezone(timezone.utc)
        end_time_utc = end_time.astimezone(timezone.utc)
        
    except ValueError as e:
        print(f"시간 형식 오류: {e}")
        print("올바른 형식: 2024-01-01T00:00:00 또는 2024-01-01T00:00:00Z")
        sys.exit(1)
    
    print(f"OpenSearch 연결 중...")
    if args.url:
        host, port, use_ssl = parse_opensearch_url(args.url)
        print(f"  URL: {args.url}")
        print(f"  호스트: {host}:{port}")
    else:
        host = args.host or os.getenv('OPENSEARCH_HOST', 'localhost')
        print(f"  호스트: {host}:{args.port}")
    print(f"  인덱스: {args.index}")
    print(f"  입력 시간 (KST): {start_time} ~ {end_time}")
    print(f"  조회 시간 (UTC): {start_time_utc} ~ {end_time_utc}")
    

    hostnames = None
    # hostname 필터 파싱
    if args.hostname_type == 'all':
        hostnames = [f"gsvp-msi-gpu{num:03d}" for num in range(1, 128)]
    elif args.hostname_type == 'upstage':
        hostnames = [f"gsvp-msi-gpu{num:03d}" for num in range(65, 128)]
    elif args.hostname_type == 'lg':
        hostnames = [f"gsvp-msi-gpu{num:03d}" for num in range(1, 65)]
    else:
        hostnames = None

    if args.hostnames:
        hostnames = [h.strip() for h in args.hostnames.split(',') if h.strip()]
        print(f"  Hostname 필터: {len(hostnames)}개 ({', '.join(hostnames[:5])}{'...' if len(hostnames) > 5 else ''})")
    elif args.hostname_pattern:
        print(f"  Hostname 패턴: {args.hostname_pattern}")
    
    # OpenSearch 클라이언트 생성
    try:
        client = create_opensearch_client(
            url=args.url,
            host=args.host,
            port=args.port,
            username=args.username,
            password=args.password,
            use_ssl=None if args.url else (not args.no_ssl),
            verify_certs=not args.no_verify
        )
    except Exception as e:
        print(f"OpenSearch 연결 실패: {e}")
        sys.exit(1)
    
    # 데이터 조회 (UTC 시간으로 전달)
    print(f"\n{args.term} 데이터 조회 중...")
    try:
        docs = fetch_usage_data(
            client=client,
            index=args.index,
            start_time=start_time_utc,
            end_time=end_time_utc,
            time_field=args.time_field,
            hostnames=hostnames,
            hostname_pattern=args.hostname_pattern,
            term=args.term
        )
        print(f"조회된 문서 수: {len(docs)}")
    except Exception as e:
        print(f"데이터 조회 실패: {e}")
        sys.exit(1)
    
    if not docs:
        print("조회된 데이터가 없습니다.")
        sys.exit(1)
    
    # 데이터 처리 및 피벗 변환
    print(f"\n{args.term} 데이터 처리 중...")
    try:
        pivot_df = process_data_to_pivot(docs, time_field=args.time_field, term=args.term)
        if pivot_df.empty:
            print("처리할 데이터가 없습니다.")
            sys.exit(1)
        print(f"피벗 테이블 생성 완료: {len(pivot_df)}행 x {len(pivot_df.columns)}열")
    except Exception as e:
        print(f"데이터 처리 실패: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    
    # CSV 저장
    print(f"\nCSV 파일 저장 중: {args.output}")
    try:
        save_to_csv(pivot_df, args.output)
    except Exception as e:
        print(f"CSV 저장 실패: {e}")
        sys.exit(1)
    
    print("\n완료!")


if __name__ == '__main__':
    main()

