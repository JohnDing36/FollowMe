import fs from 'node:fs/promises';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';

// Resolve only the installed public API in the read-only bundled dependency path.
const require = createRequire(import.meta.url);
const { Workbook, SpreadsheetFile } = await import(pathToFileURL(require.resolve('@oai/artifact-tool')).href);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const out = path.join(root, 'outputs', 'followme-excel-demo-20261120');
await fs.mkdir(out, { recursive: true });
const wb = Workbook.create();
const sheet = wb.worksheets.add('销售明细');
sheet.showGridLines = false;
sheet.getRange('A1:B5').values = [
  ['销售项目', '金额（元）'], ['产品一', 120], ['产品二', 80], ['产品三', 100], ['合计', null],
];
sheet.getRange('B5').formulas = [['=SUM(B2:B3)']];
sheet.getRange('D1:D5').values = [
  ['合计核对练习'], ['合成数据。任务：使 B5 公式覆盖全部三项。'],
  ['B5 故意漏算 B4，请亲手修正。'], ['FollowMe 只读；不会代你改表。'],
  ['支持 SUM(B2:B4) 或 B2+B3+B4。修改后按 Enter，再核验。'],
];
sheet.getRange('A1:D5').format.font = { name: 'Arial', size: 12, color: '#28233D' };
sheet.getRange('A1:D5').format.rowHeight = 30;
sheet.getRange('A1:D5').format.verticalAlignment = 'center';
sheet.getRange('A1:B1').format.fill = '#5B3ACB';
sheet.getRange('A1:B1').format.font = { name: 'Arial', size: 12, bold: true, color: '#FFFFFF' };
sheet.getRange('A1:B1').format.horizontalAlignment = 'center';
sheet.getRange('A1:A5').format.columnWidth = 18;
sheet.getRange('B1:B5').format.columnWidth = 20;
sheet.getRange('C1:C5').format.columnWidth = 3;
sheet.getRange('D1:D5').format.columnWidth = 86;
sheet.getRange('D1').format.font = { name: 'Arial', size: 16, bold: true, color: '#38236B' };
sheet.getRange('B2:B4').format.fill = '#FFF3D2';
sheet.getRange('A5:B5').format.fill = '#EEE8FF';
sheet.getRange('A5:B5').format.font.bold = true;
sheet.getRange('B2:B5').setNumberFormat('#,##0.00');
sheet.getRange('B5').conditionalFormats.addCustom('B5<>SUM(B2:B4)', { fill: '#FCE5E5', font: { color: '#9D2439' } });
const checks = [];
function check(label, expected) {
  wb.recalculate();
  const actual = sheet.getRange('B5').values[0][0];
  if (actual !== expected) throw new Error(`${label}: expected ${expected}, got ${actual}`);
  checks.push({ label, formula: sheet.getRange('B5').formulas[0][0], actual, expected });
}
check('intentional omission before edit', 200);
sheet.getRange('B5').formulas = [['=SUM(B2:B4)']];
check('correct range', 300);
sheet.getRange('B5').formulas = [['=B2+B3+B4']];
check('alternative correct formula', 300);
sheet.getRange('B4').values = [[110]];
check('actual changed input', 310);
sheet.getRange('B4').values = [[100]];
sheet.getRange('B5').formulas = [['=SUM(B2:B3)']];
check('restored intentional omission for demonstration', 200);
const inspected = await wb.inspect({ kind: 'table', range: "'销售明细'!A1:D5", include: 'values,formulas', tableMaxRows: 5, tableMaxCols: 4, maxChars: 2200 });
await fs.writeFile(path.join(out, 'sample-checks.json'), JSON.stringify({ checks, inspection: inspected.ndjson, nativeExcelVerified: false }, null, 2));
const errors = await wb.inspect({ kind: 'match', searchTerm: '#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!', options: { useRegex: true, maxResults: 20 }, maxChars: 1200 });
await fs.writeFile(path.join(out, 'formula-errors.json'), errors.ndjson);
const png = await wb.render({ sheetName: '销售明细', range: 'A1:D5', scale: 1.5, format: 'png' });
await fs.writeFile(path.join(out, 'sample-preview.png'), new Uint8Array(await png.arrayBuffer()));
const xlsx = await SpreadsheetFile.exportXlsx(wb);
await xlsx.save(path.join(out, 'FollowMe-Demo.xlsx'));
console.log(JSON.stringify({ workbook: path.join(out, 'FollowMe-Demo.xlsx'), checks }));
