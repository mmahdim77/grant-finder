/** Related past grant row from search API or program details (matches `grants_clean`). */
export type HistoricalGrant = {
  refNumber: string;
  progNameEn: string | null;
  agreementTitleEn: string | null;
  descriptionEn: string | null;
  recipientLegalName: string | null;
  recipientCountry: string | null;
  recipientProvince: string | null;
  agreementStartDate: string | null;
  agreementEndDate: string | null;
  agreementValue: number | null;
  expectedResultsEn: string | null;
  sourceUrl?: string | null;
};
