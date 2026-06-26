import re
import sys
import argparse
from pathlib import Path

def preprocess_keil_list(keil_text):
    """
    Очищает и подготавливает ассемблерный листинг из Keil для стандартного транслятора.
    Удаляет адреса команд, машинные коды, префиксы памяти C:, D: и комментарии в скобках.
    Опционально восстанавливает директивы ORG.
    """
    lines = []
    
    # Регулярное выражение для поиска строк листинга Keil:
    # C:0x0804    D8FD     DJNZ     R0,C:0803
    # Группа 1: Адрес (0x0804)
    # Группа 2: Опкоды (опционально, так как иногда их может не быть)
    # Группа 3: Мнемоника и аргументы (DJNZ R0, C:0803)
    line_re = re.compile(r'^[A-Za-z]:(0x[0-9A-Fa-f]+)\s+(?:[0-9A-Fa-f]+\s+)?(.+)$')
    
    for line in keil_text.splitlines():
        line = line.strip()
        if not line: 
            continue
        
        m = line_re.match(line)
        if m:
            addr = m.group(1)
            inst = m.group(2).strip()
            
            # 1. Замена вызовов функций: main(C:08F1) -> 08F1H
            inst = re.sub(r'[A-Za-z_]\w*\([A-Za-z]:([0-9A-Fa-f]+)\)', lambda match: '0' + match.group(1) + 'H', inst)
            
            # 2. Удаление пояснений из SFR: SP(0x81) -> SP
            inst = re.sub(r'([A-Za-z_]\w*)\(0x[0-9A-Fa-f]+\)', r'\1', inst)
            
            # 3. Удаление префиксов памяти перед адресами: C:0803 -> 0803H, C:0x0803 -> 0x0803
            def fix_addr(match):
                val = match.group(1)
                if val.lower().startswith('0x'): return val
                # Добавляем ведущий ноль, если начинается с буквы (например, F000H -> 0F000H)
                return '0' + val + 'H' if not val[0].isdigit() else val + 'H'
            
            inst = re.sub(r'[A-Za-z]:(0x[0-9A-Fa-f]+|[0-9A-Fa-f]+)', fix_addr, inst)
            
            # Добавляем ORG для восстановления абсолютных адресов (надежное позиционирование)
            lines.append(f"    ORG {addr}")
            lines.append(f"    {inst}")
        else:
            # Если строка не распознана (возможно, комментарий или чистый код), оставляем как есть
            lines.append(line)
            
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description="Инструмент подготовки Keil ASM листинга для сборки")
    parser.add_argument("input", help="Входной файл (листинг Keil)")
    parser.add_argument("-o", "--output", help="Выходной файл (.asm)", default="clean_code.asm")
    
    args = parser.parse_args()
    
    input_path = Path(args.input)
    if not input_path.exists():
        print(f"Ошибка: Файл {input_path} не найден.")
        sys.exit(1)
        
    keil_text = input_path.read_text(encoding='utf-8')
    clean_asm = preprocess_keil_list(keil_text)
    
    Path(args.output).write_text(clean_asm, encoding='utf-8')
    print(f"[Keil Prep] Очистка завершена. Подготовленный код сохранен в: {args.output}")

if __name__ == '__main__':
    # Для демонстрации (если запущен без аргументов)
    if len(sys.argv) == 1:
        test_text = """
C:0x0800  787F   MOV    R0,#0x7F
C:0x0802  E4     CLR    A
C:0x0803  F6     MOV    @R0,A
C:0x0804  D8FD   DJNZ   R0,C:0803
C:0x0806  758121 MOV    SP(0x81),#0x21
C:0x0809  020847 LJMP   C:0847
C:0x080C  0208F1 LJMP   main(C:08F1)
"""
        print("=== ДЕМОНСТРАЦИЯ (True asm 2 bin) ===")
        print("Вход (Keil list):")
        print(test_text.strip())
        print("\nВыход (Clean ASM):")
        print(preprocess_keil_list(test_text))
        print("=====================================")
        print("Использование: python keil_prep.py <input.txt> -o <output.asm>")
    else:
        main()
