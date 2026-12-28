# เทียบสนาม: ระบบ vs GameTora

รวม 306 สนาม: เดิม 142 (ใช้ค่า GameTora 134), เพิ่มใหม่ 164

## มีในระบบ ไม่มีใน GameTora (ใช้ค่าเดิม)
- Shirasagi Stakes, Fuchu Umamusume Stakes, Kokura Umamusume Stakes
- Debut, Pre-Race, Test Mile Short, Training Track Medium, Training Track Long

ชื่อ Himba เปลี่ยนเป็น Umamusume แล้ว (race id เดิม) และตัด `FukushimaHimbaStakes` ที่ซ้ำกับ `FukushimaUmamusumeStakes` ออก

## สนามเดิม: ใช้ค่า GameTora แต่คง path และจำนวนเทิร์นเดิม
| สนาม | ระยะเดิม | ระยะใหม่ | ประเภทระยะ |
|---|---|---|---|
| Naruo Kinen | 1800 | 2000 | mile → medium (8 เทิร์น) |
| Procyon Stakes | 1800 | 1400 | mile → sprint |
| Chukyo Junior Stakes | 1800 | 1600 | mile |
| Heian Stakes | 2000 | 1900 | medium |

- ย้ายสนาม: Procyon → Chukyo, Centaur → Hanshin, Diamond → Tokyo
- fan ขั้นต่ำ: เติมให้ 85 สนามที่เคยว่าง และ Manyo 0 → 350
- fan ที่ 1: Aoi 3900 → 3800, Manyo 2000 → 2400

## สนามใหม่
path สร้างอัตโนมัติจาก slope/corner ของสนาม (เป็นค่าประมาณ) หรือใช้ path เดิมเมื่อสนามและระยะตรงกัน
G1, OP, Pre-OP ใช้ icon เกรดจาก GameTora เป็นรูปสนาม

## ปฏิทิน
ลบ 7 รายการที่ไม่มีสนามออกแล้ว: Bluebird Cup, Kumotori Sho, Keihin Hai, Haneda Hai, Tokyo Derby, Furaikata Sho, Japan Dirt Classic

`Sazanka TV Hai` ใช้ id `NipponTVHai` ของปฏิทิน

## เวลาแข่งและสภาพอากาศ
- `month`, `season`, `time_of_day` มาจาก GameTora (ไม่มีช่วงเช้า)
- โอกาสสุ่มอากาศตามฤดู (`utils/race/race_climate.py`):
  ใบไม้ผลิ/ร้อน/ใบไม้ร่วง กลางวัน = อบอุ่น 60 / ฝน 30 / แดดจัด 10,
  เย็นและกลางคืน = อบอุ่น 70 / ฝน 30,
  หนาว = อบอุ่น 60 / ฝน 30 / หิมะ 10
- Shirasagi, Fuchu ใช้เดือนจากปฏิทิน, Kokura Umamusume ใช้ ม.ค. ตามการแข่งจริง
- Debut, Pre-Race, Training Track ไม่มีฤดู สุ่มแบบเดิม
