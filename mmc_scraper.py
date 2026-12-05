#!/usr/bin/env python3
"""
MMC (Malaysian Medical Council) Web Scraper
Scrapes doctor registration information from https://merits.mmc.gov.my/search

This script extracts comprehensive information about all registered doctors including:
- Full Name, Qualification, Graduated From
- Provisional Registration Number & Date
- Full Registration Number & Date
- Place(s) of Practice with APC details

It uses concurrent processing to efficiently scrape doctor records.
"""

import requests  
from bs4 import BeautifulSoup  
import time  
import re  
import html  
import pandas as pd  
from urllib.parse import urljoin 
import logging 
from typing import List, Dict  
from concurrent.futures import ThreadPoolExecutor, as_completed  
import json  
from pathlib import Path  

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)  

class MMCScraper:
    def __init__(self, delay=0.5, max_workers=10, timeout=30):
        """
        Initialize the MMC scraper with configuration settings.
        
        Args:
            delay: Time delay in seconds between requests (prevents server overload)
            max_workers: Maximum number of concurrent threads for parallel processing
            timeout: Request timeout in seconds before giving up on a request
        """
        self.base_url = "https://merits.mmc.gov.my/"  
        self.search_url = "https://merits.mmc.gov.my/search" 
        
        self.session = requests.Session()
        
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',  
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',  
            'Accept-Language': 'en-US,en;q=0.5',  
            'Accept-Encoding': 'gzip, deflate, br',  
            'Connection': 'keep-alive',  
            'Upgrade-Insecure-Requests': '1'  
        })
        
        self.delay = delay  
        self.max_workers = max_workers  
        self.timeout = timeout 
        
        self.mmc_dir = Path("/Users/ooichienzhen/Desktop/MMC") # Set the output directory
        self.mmc_dir.mkdir(exist_ok=True)  
        
        adapter = requests.adapters.HTTPAdapter(
            pool_connections=20,  
            pool_maxsize=20, 
            max_retries=3 
        )
        self.session.mount('http://', adapter)
        self.session.mount('https://', adapter)

    def perform_search(self, name="", graduated_from="", place_of_practice="", registration_type="") -> str:
        """
        Perform search with given criteria. Empty criteria retrieves all results.
        
        Args:
            name: Doctor's name to search for (empty string = all doctors)
            graduated_from: University/institution name filter
            place_of_practice: Location filter
            registration_type: Registration type filter
            
        Returns:
            HTML content of the search results page, or None if request fails
        """
        logger.info("Performing search on MMC website...")
        
        try:
            search_url = "https://merits.mmc.gov.my/search/registeredDoctor"
            
            params = {
                'name': name,  
                'graduateFrom': graduated_from,  
                'place-of-practice': place_of_practice,  
                'tindakanSiasatan': registration_type,  
                'full': '',  
                'provisional': '', 
                'tpc': '' 
            }
            
            logger.info(f"Submitting search to: {search_url}")
            logger.debug(f"Search params: {params}")
            
            response = self.session.get(search_url, params=params, timeout=self.timeout)
            response.raise_for_status() 
            logger.info("Search completed successfully")
            return response.text  
            
        except requests.RequestException as e:
            logger.error(f"Error performing search: {e}")
            return None

    def get_doctor_links_from_page(self, page_content: str) -> List[str]:
        """
        Extract doctor detail page links from search results page HTML.
        The links are embedded in JavaScript onClick events: ajaxLoadPhp('https://merits.mmc.gov.my/viewDoctor/ID/search', 'viewDoktor')
        
        Args:
            page_content: HTML content of the search results page
            
        Returns:
            List of URLs pointing to individual doctor detail pages
        """
        doctor_links = []
        
        pattern = r"ajaxLoadPhp\(&#039;https://merits\.mmc\.gov\.my/viewDoctor/(\d+)/search"
        matches = re.findall(pattern, page_content)  
        
        for doctor_id in matches:
            url = f"https://merits.mmc.gov.my/viewDoctor/{doctor_id}/search"
            if url not in doctor_links:
                doctor_links.append(url)
        
        logger.info(f"Found {len(doctor_links)} doctor detail links")
        return doctor_links

    def get_pagination_links(self, page_content: str) -> List[str]:
        """
        Extract pagination links to get all pages of search results.
        Pattern: https://merits.mmc.gov.my/search/registeredDoctor?page=2
        
        Args:
            page_content: HTML content of the search results page
            
        Returns:
            List of URLs for all pagination pages
        """
        pagination_links = []
        soup = BeautifulSoup(page_content, 'html.parser')
        
        pagination_div = soup.find('ul', class_='pagination')
        if pagination_div:
            for link in pagination_div.find_all('a', href=True):
                href = link['href']  
                full_url = urljoin(self.base_url, href)
                if full_url not in pagination_links and 'page=' in href:
                    pagination_links.append(full_url)
        
        logger.info(f"Found {len(pagination_links)} pagination links")
        return pagination_links

    def clean_text(self, text):
        """
        Clean and normalize text content extracted from HTML.
        Removes HTML entities, normalizes whitespace, and trims edges.
        
        Args:
            text: Raw text string that may contain HTML entities and extra whitespace
            
        Returns:
            Cleaned and normalized text string
        """
        if not text:
            return ""  
        text = str(text)  
        text = html.unescape(text) 
        text = re.sub(r'\s+', ' ', text)  
        return text.strip()  

    def get_field_value(self, soup, div_id):
        """
        Extract field value from doctor detail page HTML structure.
        Fields are in divs with IDs like 'div-full-name'.
        Structure: <div id="div-..."><label>Field Name</label><div class="col-sm-6">VALUE</div></div>
        
        Args:
            soup: BeautifulSoup object containing parsed HTML of doctor detail page
            div_id: ID of the div element containing the field (e.g., 'div-full-name')
            
        Returns:
            Extracted and cleaned field value, or empty string if not found
        """
        div = soup.find('div', id=div_id)
        if div:
            value_div = div.find('div', class_='col-sm-6')
            if value_div:
                text = value_div.get_text(strip=True)  
                return self.clean_text(html.unescape(text))  
        return ""  

    def parse_doctor_details(self, url: str) -> Dict:
        """
        Parse doctor details from individual doctor detail page.
        Extracts all available information about a doctor including personal info,
        registration details, and places of practice.
        Returns data in the specified format (without index - added later).
        
        Args:
            url: URL of the doctor's detail page
            
        Returns:
            Dictionary containing all extracted doctor information, or empty dict on error
        """
        try:
            time.sleep(self.delay)
            
            response = self.session.get(url, timeout=self.timeout)
            response.raise_for_status() 
            
            soup = BeautifulSoup(response.text, 'html.parser')
            
            full_name = self.get_field_value(soup, 'div-full-name') 
            qualification = self.get_field_value(soup, 'div-qualification') 
            graduated_of = self.get_field_value(soup, 'div-graduated-of')  
            
            provisional_reg_number = self.get_field_value(soup, 'div-provisional-registration-number')
            date_provisional_reg = self.get_field_value(soup, 'div-date-of-provisional-registration')
            
            full_reg_number = self.get_field_value(soup, 'div-full-registration-number')
            date_full_reg = self.get_field_value(soup, 'div-date-of-full-registration')
            
            place_of_practice = []
            practice_table = soup.find('table', class_='table')
            if practice_table:
                rows = practice_table.find('tbody')
                if rows:
                    data_rows = rows.find_all('tr')  
                    for row in data_rows:
                        cells = row.find_all('td')  
                        if len(cells) >= 5:
                            principal_cell = cells[3]  
                            others_cell = cells[4]  
                            
                            principal_text = ' '.join(principal_cell.stripped_strings)
                            others_text = ' '.join(others_cell.stripped_strings)
                            
                            practice_entry = {
                                "no": self.clean_text(cells[0].get_text()),  
                                "apc_year": self.clean_text(cells[1].get_text()), 
                                "apc_no": self.clean_text(cells[2].get_text()), 
                                "place_of_practice_principle": self.clean_text(principal_text),  
                                "place_of_practice_others": self.clean_text(others_text)  
                            }
                            place_of_practice.append(practice_entry)
            
            doctor_data = {
                "full_name": full_name,
                "qualification": qualification,
                "graduated_of": graduated_of,
                "provisional_registration_number": provisional_reg_number or "-", 
                "date_of_provisional_registration": date_provisional_reg or "-",  
                "full_registration_number": full_reg_number,
                "date_of_full_registration": date_full_reg,
                "place_of_practice": place_of_practice 
            }
            logger.info(f"Parsed doctor: {doctor_data.get('full_name', 'Unknown')}")
            return doctor_data
            
        except requests.RequestException as e:
            logger.error(f"Error fetching doctor details from {url}: {e}")
            return {}
        except Exception as e:
            logger.error(f"Error parsing doctor details from {url}: {e}")
            import traceback
            logger.error(traceback.format_exc())  #
            return {}

    def _get_all_doctor_links_fast(self) -> List[str]:
        """
        PHASE 1: Most efficient method—generate all page URLs upfront, process with multiple workers.
        This method generates all pagination URLs in advance and fetches them concurrently
        to extract doctor detail page links from all search result pages.
        
        Returns:
            List of all doctor detail page URLs found across all search result pages
        """
        logger.info("=== PHASE 1: Generating all page URLs and collecting doctor links with 30 workers ===")
        
        # This should be updated if the website structure changes
        total_pages = 19866
        
        all_page_urls = [f"https://merits.mmc.gov.my/search/registeredDoctor?page={i}" for i in range(1, total_pages + 1)]
        
        doctor_links_set = set()

        def fetch_and_extract(url):
            """
            Helper function to fetch a page and extract doctor links.
            This function is executed by worker threads.
            
            Args:
                url: URL of the search results page to fetch
                
            Returns:
                List of doctor detail page URLs found on this page
            """
            try:
                time.sleep(self.delay)  
                response = self.session.get(url, timeout=self.timeout)
                response.raise_for_status() 
                return self.get_doctor_links_from_page(response.text)
            except Exception as e:
                logger.error(f"Error fetching {url}: {e}")
                return []  

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_url = {executor.submit(fetch_and_extract, url): url for url in all_page_urls}
            
            for future in as_completed(future_to_url):
                url = future_to_url[future] 
                doctor_links = future.result()  
                doctor_links_set.update(doctor_links)  
                
                if len(doctor_links_set) % 1000 == 0:
                    logger.info(f"Progress: {len(doctor_links_set)} doctor links collected")

        logger.info(f"=== PHASE 1 COMPLETE: {len(doctor_links_set)} doctor links collected from {total_pages} === ")
        return list(doctor_links_set)  
    
    def _fetch_page_data(self, url: str):
        """
        Fetch a search results page and extract all relevant data from it.
        This is a helper method that combines fetching and parsing operations.
        
        Args:
            url: URL of the search results page to fetch
            
        Returns:
            Tuple containing:
            - html_content: Raw HTML content of the page
            - doctor_links: List of doctor detail page URLs found on this page
            - pagination_links: List of pagination URLs found on this page
        """
        time.sleep(self.delay) 
        response = self.session.get(url, timeout=self.timeout)
        response.raise_for_status() 
        html_content = response.text  
        
        doctor_links = self.get_doctor_links_from_page(html_content)
        pagination_links = self.get_pagination_links(html_content)
        
        return html_content, doctor_links, pagination_links

    def _parse_doctors_concurrent(self, doctor_links: List[str]) -> List[Dict]:
        """
        PHASE 2: Parse doctors concurrently using ThreadPoolExecutor.
        This method processes multiple doctor detail pages in parallel to speed up scraping.
        
        Args:
            doctor_links: List of URLs pointing to doctor detail pages
            
        Returns:
            List of dictionaries containing parsed doctor data
        """
        all_doctors = [] 
        completed_count = 0  
        failed_count = 0  
        total_count = len(doctor_links)  
        failed_urls = []  
        
        logger.info(f"=== PHASE 2: Processing {total_count} doctors with {self.max_workers} workers ===")
        
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_url = {
                executor.submit(self._parse_single_doctor_with_delay, url): url 
                for url in doctor_links
            }
            
            for future in as_completed(future_to_url):
                url = future_to_url[future]  
                try:
                    doctor_data = future.result(timeout=self.timeout + 10)
                    
                    if doctor_data and doctor_data.get('full_name'):
                        all_doctors.append(doctor_data)  
                        completed_count += 1  
                    else:
                        logger.warning(f"Invalid or empty data from {url}")
                        failed_urls.append(url)  #
                        failed_count += 1  
                    
                    if (completed_count + failed_count) % 50 == 0 or (completed_count + failed_count) == total_count:
                        success_rate = completed_count / (completed_count + failed_count) * 100 if (completed_count + failed_count) > 0 else 0
                        logger.info(f"Progress: {completed_count + failed_count}/{total_count} processed ({success_rate:.1f}% success)")
                        
                except Exception as e:
                    logger.error(f"Error processing {url}: {e}")
                    failed_urls.append(url)  
                    failed_count += 1  
        
        logger.info(f"=== PHASE 2 COMPLETE: Successfully parsed {completed_count} doctors, {failed_count} failed === ")
        if failed_urls:
            logger.warning(f"Failed URLs ({len(failed_urls)}): {failed_urls[:5]}..." if len(failed_urls) > 5 else f"Failed URLs: {failed_urls}")
        
        return all_doctors

    def _parse_single_doctor_with_delay(self, url: str) -> Dict:
        """
        Parse single doctor detail page with controlled delay and retry logic.
        This method adds resilience by retrying failed requests up to 3 times (Should be unlimited)
        
        Args:
            url: URL of the doctor detail page to parse
            
        Returns:
            Dictionary containing parsed doctor data, or empty dict if all attempts fail
        """
        if self.delay > 0:
            time.sleep(self.delay)
        
        for attempt in range(3):
            try:
                result = self.parse_doctor_details(url)
                
                if result and result.get('full_name'):
                    return result  
                elif attempt < 2:
                    logger.debug(f"Attempt {attempt + 1} failed for {url}, retrying...")
                    time.sleep(1)  
                    
            except Exception as e:
                if attempt < 2:
                    logger.debug(f"Attempt {attempt + 1} failed for {url}: {e}, retrying...")
                    time.sleep(1) 
                else:
                    logger.error(f"All attempts failed for {url}: {e}")
        
        return {}

    def scrape_all_doctors(self, output_file=None, batch_size=1000):
        """
        Optimized main scraping function with two-phase approach.
        Phase 1: Collect all doctor detail page URLs from search results.
        Phase 2: Parse doctor details in batches to manage memory usage.
        
        Args:
            output_file: Path to output JSON file (defaults to mmc_doctors.json in MMC directory)
            batch_size: Number of doctors to process per batch (helps manage memory)
            
        Returns:
            List of dictionaries containing all scraped doctor data
        """
        if output_file is None:
            output_file = str(self.mmc_dir / "mmc_doctors.json")
        
        doctor_links = self._get_all_doctor_links_fast()
        
        if not doctor_links:
            logger.error("No doctor links found!")
            return []
        
        all_doctors = [] 
        
        for i in range(0, len(doctor_links), batch_size):
            batch_links = doctor_links[i:i + batch_size]
            batch_start_index = i
            
            logger.info(f"Processing batch {i//batch_size + 1}: doctors {batch_start_index + 1} to {batch_start_index + len(batch_links)}")
            
            batch_doctors = self._parse_doctors_concurrent(batch_links)
            all_doctors.extend(batch_doctors)  
            logger.info(f"Batch {i//batch_size + 1} complete. Total doctors: {len(all_doctors)}.")
        
        for idx, doctor in enumerate(all_doctors, 1):
            doctor['index'] = str(idx)
        
        self.validate_and_summarize_results(doctor_links, all_doctors)
        
        logger.info(f"=== SCRAPING COMPLETE: {len(all_doctors)} doctors scraped ===")
        
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(all_doctors, f, ensure_ascii=False, indent=2)
        
        if all_doctors:
            csv_file = output_file.replace('.json', '.csv')
            self._save_to_csv(all_doctors, csv_file)
        
        return all_doctors

    def _save_to_csv(self, doctors: List[Dict], csv_file: str):
        """
        Save doctor data to CSV file format.
        Converts the list of doctor dictionaries to a CSV file with proper formatting.
        Also creates a JSON file.
        
        Args:
            doctors: List of doctor data dictionaries to save
            csv_file: Path where the CSV file should be saved
        """
        try:
            df = pd.DataFrame(doctors)

            required_columns = [
                'index',  
                'full_name',  
                'qualification',  
                'graduated_of',  
                'provisional_registration_number',  
                'date_of_provisional_registration',  
                'full_registration_number',  
                'date_of_full_registration',  
                'place_of_practice'  
            ]
            
            for col in required_columns:
                if col not in df.columns:
                    if col == 'place_of_practice':
                        df[col] = [[] for _ in range(len(df))]
                    else:
                        df[col] = ''
            
            df = df[required_columns]
            
            df_csv = df.copy()
            df_csv['place_of_practice'] = df_csv['place_of_practice'].apply(
                lambda x: json.dumps(x, ensure_ascii=False) if isinstance(x, list) else x
            )
            
            df_csv.to_csv(csv_file, index=False, encoding='utf-8-sig')
            logger.info(f"CSV saved to {csv_file}")
            
            json_filename = csv_file.replace('.csv', '.json')
            json_data = df.to_dict('records')  
            
            with open(json_filename, 'w', encoding='utf-8') as f:
                json.dump(json_data, f, indent=2, ensure_ascii=False)
            logger.info(f"JSON saved to {json_filename}")
            
        except Exception as e:
            logger.error(f"Error saving CSV: {e}")

    def validate_and_summarize_results(self, doctor_links: List[str], doctors: List[Dict]) -> Dict[str, int]:
        """
        Validate scraping results and provide detailed summary statistics.
        Compares the number of links found vs. successfully parsed to detect data loss.
        
        Args:
            doctor_links: List of all doctor detail page URLs that were discovered
            doctors: List of successfully parsed doctor data dictionaries
            
        Returns:
            Dictionary containing validation statistics
        """
        summary = {
            'total_links_found': len(doctor_links),  
            'total_doctors_parsed': len(doctors),  
            'missing_count': len(doctor_links) - len(doctors),  
            'valid_names': 0,  
            'empty_names': 0,  
        }
        
        for doctor in doctors:
            name = str(doctor.get('full_name', '')).strip()  
            if name:
                summary['valid_names'] += 1  
            else:
                summary['empty_names'] += 1  
        
        logger.info("=== SCRAPING VALIDATION SUMMARY ===")
        logger.info(f"Total doctor links discovered: {summary['total_links_found']}")
        logger.info(f"Total doctors successfully parsed: {summary['total_doctors_parsed']}")
        logger.info(f"Missing doctors (links - parsed): {summary['missing_count']}")
        logger.info(f"Valid names: {summary['valid_names']}")
        logger.info(f"Empty names: {summary['empty_names']}")
        
        if summary['missing_count'] > 0:
            logger.warning(f"INCONSISTENCY DETECTED: {summary['missing_count']} doctors missing!")
        
        return summary


def main():
    """
    Main function to run the MMC scraper.
    Provides command-line interface with options for test mode, worker count, delays, etc.
    """
    import argparse  
    
    parser = argparse.ArgumentParser(description='MMC Malaysia Doctor Scraper')
    parser.add_argument('--test', action='store_true', help='Test mode with 3 doctors')  
    parser.add_argument('--fast', action='store_true', help='Use fast mode (20 workers)')  
    parser.add_argument('--workers', type=int, default=10, help='Number of concurrent workers (default: 10)')  
    parser.add_argument('--delay', type=float, default=0.5, help='Delay between requests in seconds (default: 0.5)')  
    parser.add_argument('--batch-size', type=int, default=1000, help='Batch size for progress saving (default: 1000)')  
    
    args = parser.parse_args()
    
    workers = 20 if args.fast else args.workers
    
    mmc_dir = "/Users/ooichienzhen/Desktop/MMC"
    
    scraper = MMCScraper(
        delay=args.delay,  
        max_workers=workers,  
        timeout=30  
    )
    
    try:
        if args.test:
            logger.info("TEST MODE: Scraping first 3 doctors...")
            
            search_results = scraper.perform_search()
            if search_results:
                links = scraper.get_doctor_links_from_page(search_results)[:3]
                
                doctors = [scraper.parse_doctor_details(url) for url in links]
                doctors = [d for d in doctors if d]
                
                for idx, doctor in enumerate(doctors, 1):
                    doctor['index'] = str(idx)
                
                csv_filename = str(Path(mmc_dir) / 'test_mmc_doctors.csv')
                json_filename = str(Path(mmc_dir) / 'test_mmc_doctors.json')
                
                if doctors:
                    with open(json_filename, 'w', encoding='utf-8') as f:
                        json.dump(doctors, f, ensure_ascii=False, indent=2)
                    
                    scraper._save_to_csv(doctors, csv_filename)
                    logger.info(f"TEST COMPLETE: Scraped {len(doctors)} doctors")
        else:
            logger.info(f"Starting FULL SCRAPE with {workers} workers, {args.delay}s delay, batch size {args.batch_size}")
            
            json_filename = str(Path(mmc_dir) / 'mmc_doctors.json')
            
            scraper.scrape_all_doctors(json_filename, batch_size=args.batch_size)
    
    except KeyboardInterrupt:
        logger.info("Scraping interrupted by user")
    except Exception as e:
        logger.error(f"Error: {e}")


if __name__ == "__main__":
    main()

