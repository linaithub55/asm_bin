"""
╔══════════════════════════════════════════════════════════════════════╗
║  Табличный транслятор asm → bin для микроконтроллера 8051           ║
║  (AT89C51 / AT89S51 / Intel 8051)                                  ║
║                                                                     ║
║  Архитектура: Table-Driven (табличная)                              ║
║  Двухпроходная сборка (метки, прямые ссылки)                        ║
║                                                                     ║
║  ┌──────────────────────────────────────────────────────────────┐   ║
║  │  Чтобы добавить инструкцию — добавьте ОДНУ строку           │   ║
║  │  в INSTRUCTION_TABLE. Движок сделает всё остальное!         │   ║
║  └──────────────────────────────────────────────────────────────┘   ║
╚══════════════════════════════════════════════════════════════════════╝

Формат строки таблицы:
    ('МНЕМОНИКА', ('тип_операнда1', 'тип_операнда2', ...), базовый_опкод),

    Необязательный 4-й элемент — кортеж порядка байтов:
    ('MOV', ('direct', 'direct'), 0x85, (1, 0)),  # src перед dest

Типы операндов:
    'A'         — аккумулятор                 (0 доп. байт)
    'C'         — бит переноса (carry)        (0 доп. байт)
    'DPTR'      — указатель данных            (0 доп. байт)
    'AB'        — пара A + B                  (0 доп. байт)
    'Rn'        — регистр R0–R7               (0 доп. байт, номер в опкоде бит 0-2)
    '@Ri'       — косвенная @R0/@R1           (0 доп. байт, индекс в опкоде бит 0)
    '@A+DPTR'   — индексная адресация         (0 доп. байт)
    '@A+PC'     — индексная адресация         (0 доп. байт)
    '@DPTR'     — внешняя память              (0 доп. байт)
    'direct'    — прямой 8-бит адрес          (1 доп. байт)
    '#data'     — непосредственное 8-бит      (1 доп. байт)
    'bit'       — битовый адрес               (1 доп. байт)
    '/bit'      — инвертированный бит         (1 доп. байт)
    'rel'       — относительное смещение      (1 доп. байт)
    'addr11'    — 11-бит адрес                (1 доп. байт + 3 бита в опкоде)
    '#data16'   — непосредственное 16-бит     (2 доп. байта, hi-lo)
    'addr16'    — абсолютный 16-бит адрес     (2 доп. байта, hi-lo)

Пример — как добавить инструкцию XRL A, Rn:
    ('XRL', ('A', 'Rn'), 0x68),
"""

import re
import sys
from collections import defaultdict


# ╔══════════════════════════════════════════════════════════════════════╗
# ║  ТАБЛИЦА ИНСТРУКЦИЙ — единственное место для добавления команд     ║
# ╚══════════════════════════════════════════════════════════════════════╝

INSTRUCTION_TABLE = [
    # ─── Управление ────────────────────────────────────────────────────
    #  Мнемоника   Операнды                   Опкод
    ('NOP',        (),                         0x00),
    ('RET',        (),                         0x22),
    ('RETI',       (),                         0x32),

    # ─── Инкремент / Декремент ─────────────────────────────────────────
    ('INC',        ('A',),                     0x04),
    ('INC',        ('Rn',),                    0x08),
    ('INC',        ('@Ri',),                   0x06),
    ('INC',        ('direct',),                0x05),
    ('INC',        ('DPTR',),                  0xA3),

    ('DEC',        ('A',),                     0x14),
    ('DEC',        ('Rn',),                    0x18),
    ('DEC',        ('@Ri',),                   0x16),
    ('DEC',        ('direct',),                0x15),

    # ─── Сложение ──────────────────────────────────────────────────────
    ('ADD',        ('A', 'Rn'),                0x28),
    ('ADD',        ('A', '@Ri'),               0x26),
    ('ADD',        ('A', '#data'),             0x24),
    ('ADD',        ('A', 'direct'),            0x25),

    ('ADDC',       ('A', 'Rn'),                0x38),
    ('ADDC',       ('A', '@Ri'),               0x36),
    ('ADDC',       ('A', '#data'),             0x34),
    ('ADDC',       ('A', 'direct'),            0x35),

    # ─── Вычитание ─────────────────────────────────────────────────────
    ('SUBB',       ('A', 'Rn'),                0x98),
    ('SUBB',       ('A', '@Ri'),               0x96),
    ('SUBB',       ('A', '#data'),             0x94),
    ('SUBB',       ('A', 'direct'),            0x95),

    # ─── Умножение / Деление / Десятичная коррекция ────────────────────
    ('MUL',        ('AB',),                    0xA4),
    ('DIV',        ('AB',),                    0x84),
    ('DA',         ('A',),                     0xD4),

    # ─── Логика: AND ───────────────────────────────────────────────────
    ('ANL',        ('A', 'Rn'),                0x58),
    ('ANL',        ('A', '@Ri'),               0x56),
    ('ANL',        ('A', '#data'),             0x54),
    ('ANL',        ('A', 'direct'),            0x55),
    ('ANL',        ('direct', 'A'),            0x52),
    ('ANL',        ('direct', '#data'),        0x53),
    ('ANL',        ('C', 'bit'),               0x82),
    ('ANL',        ('C', '/bit'),              0xB0),

    # ─── Логика: OR ────────────────────────────────────────────────────
    ('ORL',        ('A', 'Rn'),                0x48),
    ('ORL',        ('A', '@Ri'),               0x46),
    ('ORL',        ('A', '#data'),             0x44),
    ('ORL',        ('A', 'direct'),            0x45),
    ('ORL',        ('direct', 'A'),            0x42),
    ('ORL',        ('direct', '#data'),        0x43),
    ('ORL',        ('C', 'bit'),               0x72),
    ('ORL',        ('C', '/bit'),              0xA0),

    # ─── Логика: XOR ───────────────────────────────────────────────────
    ('XRL',        ('A', 'Rn'),                0x68),
    ('XRL',        ('A', '@Ri'),               0x66),
    ('XRL',        ('A', '#data'),             0x64),
    ('XRL',        ('A', 'direct'),            0x65),
    ('XRL',        ('direct', 'A'),            0x62),
    ('XRL',        ('direct', '#data'),        0x63),

    # ─── Очистка / Инверсия / Установка бит ────────────────────────────
    ('CLR',        ('A',),                     0xE4),
    ('CLR',        ('C',),                     0xC3),
    ('CLR',        ('bit',),                   0xC2),

    ('CPL',        ('A',),                     0xF4),
    ('CPL',        ('C',),                     0xB3),
    ('CPL',        ('bit',),                   0xB2),

    ('SETB',       ('C',),                     0xD3),
    ('SETB',       ('bit',),                   0xD2),

    # ─── Сдвиги и обмен ───────────────────────────────────────────────
    ('RL',         ('A',),                     0x23),
    ('RLC',        ('A',),                     0x33),
    ('RR',         ('A',),                     0x03),
    ('RRC',        ('A',),                     0x13),
    ('SWAP',       ('A',),                     0xC4),

    # ─── Передача данных: MOV ──────────────────────────────────────────
    # MOV A, источник
    ('MOV',        ('A', 'Rn'),                0xE8),
    ('MOV',        ('A', '@Ri'),               0xE6),
    ('MOV',        ('A', '#data'),             0x74),
    ('MOV',        ('A', 'direct'),            0xE5),
    # MOV Rn, источник
    ('MOV',        ('Rn', 'A'),                0xF8),
    ('MOV',        ('Rn', '#data'),            0x78),
    ('MOV',        ('Rn', 'direct'),           0xA8),
    # MOV @Ri, источник
    ('MOV',        ('@Ri', 'A'),               0xF6),
    ('MOV',        ('@Ri', '#data'),           0x76),
    ('MOV',        ('@Ri', 'direct'),          0xA6),
    # MOV direct, источник
    ('MOV',        ('direct', 'A'),            0xF5),
    ('MOV',        ('direct', 'Rn'),           0x88),
    ('MOV',        ('direct', '@Ri'),          0x86),
    ('MOV',        ('direct', '#data'),        0x75),
    ('MOV',        ('direct', 'direct'),       0x85, (1, 0)),  # ← src перед dest в байтах!
    # MOV специальные
    ('MOV',        ('DPTR', '#data16'),        0x90),
    ('MOV',        ('C', 'bit'),               0xA2),
    ('MOV',        ('bit', 'C'),               0x92),

    # ─── MOVC (чтение кодовой памяти) ──────────────────────────────────
    ('MOVC',       ('A', '@A+DPTR'),           0x93),
    ('MOVC',       ('A', '@A+PC'),             0x83),

    # ─── MOVX (внешняя память) ─────────────────────────────────────────
    ('MOVX',       ('A', '@DPTR'),             0xE0),
    ('MOVX',       ('A', '@Ri'),               0xE2),
    ('MOVX',       ('@DPTR', 'A'),             0xF0),
    ('MOVX',       ('@Ri', 'A'),               0xF2),

    # ─── Обмен ─────────────────────────────────────────────────────────
    ('XCH',        ('A', 'Rn'),                0xC8),
    ('XCH',        ('A', '@Ri'),               0xC6),
    ('XCH',        ('A', 'direct'),            0xC5),
    ('XCHD',       ('A', '@Ri'),               0xD6),

    # ─── Стек ──────────────────────────────────────────────────────────
    ('PUSH',       ('direct',),                0xC0),
    ('POP',        ('direct',),                0xD0),

    # ─── Безусловные переходы и вызовы ─────────────────────────────────
    ('LJMP',       ('addr16',),                0x02),
    ('AJMP',       ('addr11',),                0x01),
    ('SJMP',       ('rel',),                   0x80),
    ('LCALL',      ('addr16',),                0x12),
    ('ACALL',      ('addr11',),                0x11),
    ('JMP',        ('@A+DPTR',),               0x73),

    # ─── Условные переходы ─────────────────────────────────────────────
    ('JZ',         ('rel',),                   0x60),
    ('JNZ',        ('rel',),                   0x70),
    ('JC',         ('rel',),                   0x40),
    ('JNC',        ('rel',),                   0x50),
    ('JB',         ('bit', 'rel'),             0x20),
    ('JNB',        ('bit', 'rel'),             0x30),
    ('JBC',        ('bit', 'rel'),             0x10),

    # ─── Циклы и сравнения ─────────────────────────────────────────────
    ('DJNZ',       ('Rn', 'rel'),              0xD8),
    ('DJNZ',       ('direct', 'rel'),          0xD5),

    ('CJNE',       ('A', 'direct', 'rel'),     0xB5),
    ('CJNE',       ('A', '#data', 'rel'),      0xB4),
    ('CJNE',       ('Rn', '#data', 'rel'),     0xB8),
    ('CJNE',       ('@Ri', '#data', 'rel'),    0xB6),
]


# ╔══════════════════════════════════════════════════════════════════════╗
# ║  КАРТЫ СПЕЦИАЛЬНЫХ РЕГИСТРОВ И БИТОВ                               ║
# ╚══════════════════════════════════════════════════════════════════════╝

SFR_MAP = {
    'P0': 0x80, 'SP': 0x81, 'DPL': 0x82, 'DPH': 0x83, 'PCON': 0x87,
    'TCON': 0x88, 'TMOD': 0x89, 'TL0': 0x8A, 'TL1': 0x8B,
    'TH0': 0x8C, 'TH1': 0x8D,
    'P1': 0x90, 'SCON': 0x98, 'SBUF': 0x99,
    'P2': 0xA0, 'IE': 0xA8,
    'P3': 0xB0, 'IP': 0xB8,
    'PSW': 0xD0, 'ACC': 0xE0, 'B': 0xF0,
}

BIT_MAP = {
    # PSW
    'CY': 0xD7, 'AC': 0xD6, 'F0': 0xD4, 'RS1': 0xD4, 'RS0': 0xD3,
    'OV': 0xD2, 'P': 0xD0,
    # TCON
    'TF1': 0x8F, 'TR1': 0x8E, 'TF0': 0x8D, 'TR0': 0x8C,
    'IE1': 0x8B, 'IT1': 0x8A, 'IE0': 0x89, 'IT0': 0x88,
    # IE
    'EA': 0xAF, 'ES': 0xAC, 'ET1': 0xAB, 'EX1': 0xAA,
    'ET0': 0xA9, 'EX0': 0xA8,
    # IP
    'PS': 0xBC, 'PT1': 0xBB, 'PX1': 0xBA, 'PT0': 0xB9, 'PX0': 0xB8,
    # SCON
    'SM0': 0x9F, 'SM1': 0x9E, 'SM2': 0x9D, 'REN': 0x9C,
    'TB8': 0x9B, 'RB8': 0x9A, 'TI': 0x99, 'RI': 0x98,
}


# ╔══════════════════════════════════════════════════════════════════════╗
# ║  КОНФИГУРАЦИЯ ДВИЖКА (менять не нужно)                             ║
# ╚══════════════════════════════════════════════════════════════════════╝

# Сколько дополнительных байт порождает каждый тип операнда
OPERAND_SIZE = {
    'A': 0, 'C': 0, 'DPTR': 0, 'AB': 0,
    'Rn': 0, '@Ri': 0,
    '@A+DPTR': 0, '@A+PC': 0, '@DPTR': 0,
    'direct': 1, '#data': 1, 'bit': 1, '/bit': 1, 'rel': 1,
    'addr11': 1,
    '#data16': 2, 'addr16': 2,
}

# Какие классифицированные типы (из classify_operand) совместимы
# с какими ожидаемыми типами из таблицы инструкций.
# classify_operand возвращает одно из:
#   'A', 'C', 'DPTR', 'AB', '@A+DPTR', '@A+PC', '@DPTR',
#   'Rn', '@Ri', 'immediate', '/value', 'value'
MATCH_RULES = {
    'A':        {'A'},
    'C':        {'C'},
    'DPTR':     {'DPTR'},
    'AB':       {'AB'},
    '@A+DPTR':  {'@A+DPTR'},
    '@A+PC':    {'@A+PC'},
    '@DPTR':    {'@DPTR'},
    'Rn':       {'Rn'},
    '@Ri':      {'@Ri'},
    '#data':    {'immediate'},
    '#data16':  {'immediate'},
    'direct':   {'value'},
    'bit':      {'value'},
    '/bit':     {'/value'},
    'rel':      {'value'},
    'addr16':   {'value'},
    'addr11':   {'value'},
}


# ╔══════════════════════════════════════════════════════════════════════╗
# ║  ДВИЖОК АССЕМБЛЕРА                                                 ║
# ╚══════════════════════════════════════════════════════════════════════╝

class Assembler8051:
    """
    Табличный ассемблер 8051 с двухпроходной сборкой.

    Основной цикл работы:
      1. Классифицировать операнды из текста → 'A', 'Rn', 'value', 'immediate' и т.д.
      2. Найти подходящую форму в таблице (match по типам)
      3. Разрешить значения операндов (числа, метки, SFR, биты)
      4. Закодировать: опкод + дополнительные байты
    """

    def __init__(self):
        self.labels = {}
        self._forms = defaultdict(list)
        self._build_lookup()

    def _build_lookup(self):
        """Строит словарь мнемоника → список форм из плоской таблицы."""
        for entry in INSTRUCTION_TABLE:
            mnemonic = entry[0]
            operands = entry[1]
            opcode = entry[2]
            byte_order = entry[3] if len(entry) > 3 else None
            self._forms[mnemonic].append((operands, opcode, byte_order))

    # ─── Классификация операнда ─────────────────────────────────────────

    @staticmethod
    def classify_operand(token):
        """
        Определяет тип операнда из исходного текста.
        Возвращает (classified_type, extra_value).

        Примеры:
            'A'       → ('A', None)
            'R3'      → ('Rn', 3)
            '@R1'     → ('@Ri', 1)
            '#55H'    → ('immediate', None)
            'P1'      → ('value', None)
            '/TF0'    → ('/value', None)
            '@A+DPTR' → ('@A+DPTR', None)
        """
        t = token.strip()
        tu = t.upper().replace(' ', '')

        # Точные ключевые слова
        if tu == 'A':       return ('A', None)
        if tu == 'C':       return ('C', None)
        if tu == 'DPTR':    return ('DPTR', None)
        if tu == 'AB':      return ('AB', None)
        if tu == '@A+DPTR': return ('@A+DPTR', None)
        if tu == '@A+PC':   return ('@A+PC', None)
        if tu == '@DPTR':   return ('@DPTR', None)

        # Регистры R0–R7
        m = re.match(r'^R([0-7])$', tu)
        if m:
            return ('Rn', int(m.group(1)))

        # Косвенная адресация @R0/@R1
        m = re.match(r'^@R([01])$', tu)
        if m:
            return ('@Ri', int(m.group(1)))

        # Непосредственное значение #...
        if t.startswith('#'):
            return ('immediate', None)

        # Инвертированный бит /bit или !bit
        if t.startswith('/') or t.startswith('!'):
            return ('/value', None)

        # Всё остальное — значение (число, SFR-имя, метка)
        return ('value', None)

    # ─── Сопоставление формы ────────────────────────────────────────────

    def _match_form(self, classified_ops, form_operands):
        """Проверяет, совпадает ли набор классифицированных операндов с формой."""
        if len(classified_ops) != len(form_operands):
            return False
        for (ctype, _), expected in zip(classified_ops, form_operands):
            if ctype not in MATCH_RULES.get(expected, set()):
                return False
        return True

    def _find_form(self, mnemonic, args):
        """
        Находит подходящую форму инструкции из таблицы.
        Возвращает (operands, opcode, byte_order) или выбрасывает ошибку.
        """
        classified = [self.classify_operand(a) for a in args]

        for form in self._forms.get(mnemonic, []):
            if self._match_form(classified, form[0]):
                return form

        # Формируем понятное сообщение об ошибке
        available = self._forms.get(mnemonic, [])
        if not available:
            raise SyntaxError(f"Неизвестная мнемоника: {mnemonic}")

        forms_str = '\n'.join(
            f"    {mnemonic} {', '.join(ops) if ops else ''}"
            for ops, _, _ in available
        )
        raise SyntaxError(
            f"Не найдена форма для: {mnemonic} {', '.join(args)}\n"
            f"  Доступные формы:\n{forms_str}"
        )

    # ─── Размер инструкции ──────────────────────────────────────────────

    @staticmethod
    def _form_size(operands):
        """Вычисляет размер инструкции в байтах по типам операндов."""
        return 1 + sum(OPERAND_SIZE[op] for op in operands)

    # ─── Парсинг чисел ──────────────────────────────────────────────────

    @staticmethod
    def parse_number(token):
        """Конвертирует строковое представление числа в int."""
        token = token.strip().upper()
        if token.startswith('#'):
            token = token[1:]
        try:
            if token.endswith('H'):
                return int(token[:-1], 16)
            elif token.endswith('B'):
                return int(token[:-1], 2)
            elif token.startswith('0X'):
                return int(token, 16)
            else:
                try:
                    return int(token, 10)
                except ValueError:
                    return int(token, 16)
        except ValueError:
            raise ValueError(f"Неверный формат числа: {token}")

    # ─── Разрешение адресов ─────────────────────────────────────────────

    def resolve_direct(self, token):
        """Разрешает прямой адрес: число или SFR-имя."""
        tu = token.strip().upper()
        if tu in SFR_MAP:
            return SFR_MAP[tu]
        return self.parse_number(token)

    def resolve_bit(self, token):
        """Разрешает битовый адрес: имя бита, SFR.n, или число."""
        tu = token.strip().upper()
        if tu in BIT_MAP:
            return BIT_MAP[tu]
        # Формат SFR.bit или addr.bit (например P1.3, ACC.7, 20H.5)
        m = re.match(r'^([A-Z_]\w*|\d[\dA-F]*H?)\.([0-7])$', tu)
        if m:
            base_name, bit_num = m.group(1), int(m.group(2))
            if base_name in SFR_MAP:
                base_addr = SFR_MAP[base_name]
            else:
                base_addr = self.parse_number(base_name)
            # Битово-адресуемые SFR: адрес кратен 8 и ≥ 0x80
            if base_addr >= 0x80 and (base_addr & 0x07) == 0:
                return base_addr + bit_num
            # Область внутренней RAM 0x20–0x2F
            elif 0x20 <= base_addr <= 0x2F:
                return (base_addr - 0x20) * 8 + bit_num
            return base_addr + bit_num
        return self.parse_number(token)

    def resolve_addr16(self, token):
        """Разрешает 16-битный адрес (число или метка)."""
        tu = token.strip().upper()
        if tu in self.labels:
            return self.labels[tu]
        return self.parse_number(token)

    def resolve_rel(self, token, instr_addr, instr_size):
        """Вычисляет относительное смещение для условных переходов."""
        target = self.resolve_addr16(token)
        offset = target - (instr_addr + instr_size)
        if not -128 <= offset <= 127:
            raise ValueError(
                f"Смещение {offset} вне диапазона [-128..+127] для '{token}'"
            )
        return offset & 0xFF

    # ─── Разрешение одного операнда ─────────────────────────────────────

    def resolve_operand(self, token, op_type, instr_addr, instr_size):
        """Разрешает значение операнда по его ожидаемому типу из таблицы."""
        # Типы без значения (закодированы неявно)
        if op_type in ('A', 'C', 'DPTR', 'AB', '@A+DPTR', '@A+PC', '@DPTR'):
            return None

        t = token.strip()
        tu = t.upper()

        if op_type == 'Rn':
            return int(re.match(r'R([0-7])', tu).group(1))

        if op_type == '@Ri':
            return int(re.match(r'@R([01])', tu).group(1))

        if op_type == 'direct':
            return self.resolve_direct(t) & 0xFF

        if op_type == '#data':
            return self.parse_number(t) & 0xFF

        if op_type == '#data16':
            return self.parse_number(t) & 0xFFFF

        if op_type == 'bit':
            return self.resolve_bit(t) & 0xFF

        if op_type == '/bit':
            return self.resolve_bit(t.lstrip('/!')) & 0xFF

        if op_type == 'rel':
            return self.resolve_rel(t, instr_addr, instr_size)

        if op_type in ('addr16', 'addr11'):
            return self.resolve_addr16(t) & 0xFFFF

        raise ValueError(f"Неизвестный тип операнда: {op_type}")

    # ─── Кодирование инструкции ─────────────────────────────────────────

    def encode(self, form, args, addr):
        """
        Кодирует инструкцию в машинный код.
        form = (operand_types, base_opcode, byte_order_or_None)
        """
        operands, base_opcode, byte_order = form
        size = self._form_size(operands)

        # 1. Разрешаем все операнды
        values = []
        for i, op_type in enumerate(operands):
            values.append(self.resolve_operand(args[i], op_type, addr, size))

        # 2. Формируем байт опкода (Rn, @Ri, addr11 кодируются в нём)
        opcode = base_opcode
        for i, op_type in enumerate(operands):
            if op_type == 'Rn':
                opcode |= values[i]           # биты 0–2
            elif op_type == '@Ri':
                opcode |= values[i]           # бит 0
            elif op_type == 'addr11':
                opcode |= ((values[i] >> 8) & 0x07) << 5  # биты 7–5

        result = bytearray([opcode])

        # 3. Добавляем дополнительные байты в заданном порядке
        order = byte_order if byte_order else tuple(range(len(operands)))
        for idx in order:
            op_type = operands[idx]
            val = values[idx]
            extra = OPERAND_SIZE[op_type]
            if extra == 1:
                result.append(val & 0xFF)
            elif extra == 2:
                result.append((val >> 8) & 0xFF)
                result.append(val & 0xFF)

        return bytes(result)

    # ─── Разбор строки ──────────────────────────────────────────────────

    @staticmethod
    def tokenize_line(line):
        """
        Разбирает строку на (метка, мнемоника, [аргументы]).
        Удаляет комментарии (после ';').
        """
        line = line.split(';')[0].strip()
        if not line:
            return None, None, []

        # Проверяем метку (label:)
        label = None
        m = re.match(r'^([A-Za-z_]\w*)\s*:', line)
        if m:
            label = m.group(1).upper()
            line = line[m.end():].strip()
            if not line:
                return label, None, []

        # Мнемоника и аргументы
        parts = line.split(None, 1)
        mnemonic = parts[0].upper()
        args = []
        if len(parts) > 1:
            args = [a.strip() for a in parts[1].split(',') if a.strip()]

        return label, mnemonic, args

    # ─── Директивы (DB, DW, ORG, EQU, END) ─────────────────────────────

    def _directive_size(self, mnemonic, args):
        """Возвращает размер данных, порождаемых директивой."""
        if mnemonic == 'DB':
            total = 0
            for a in args:
                a = a.strip()
                if (a.startswith("'") and a.endswith("'")) or \
                   (a.startswith('"') and a.endswith('"')):
                    total += len(a) - 2
                else:
                    total += 1
            return total
        if mnemonic == 'DW':
            return len(args) * 2
        return 0

    def _encode_directive(self, mnemonic, args):
        """Кодирует директиву в байты."""
        if mnemonic == 'DB':
            result = bytearray()
            for a in args:
                a = a.strip()
                if (a.startswith("'") and a.endswith("'")) or \
                   (a.startswith('"') and a.endswith('"')):
                    for ch in a[1:-1]:
                        result.append(ord(ch))
                else:
                    result.append(self.parse_number(a) & 0xFF)
            return bytes(result)

        if mnemonic == 'DW':
            result = bytearray()
            for a in args:
                val = self.parse_number(a.strip()) & 0xFFFF
                result.append((val >> 8) & 0xFF)
                result.append(val & 0xFF)
            return bytes(result)

        return b''

    # ─── Главный метод: двухпроходная сборка ────────────────────────────

    def assemble(self, source_code):
        """
        Транслирует текст программы на ассемблере 8051 в машинный код.

        Первый проход: собирает метки, вычисляет адреса.
        Второй проход: генерирует машинный код.
        """
        lines = source_code.splitlines()
        DIRECTIVES = {'ORG', 'EQU', 'END', 'DB', 'DW'}

        # ════════════════════════════════════════════════════════════
        # ПЕРВЫЙ ПРОХОД: метки и размеры
        # ════════════════════════════════════════════════════════════
        self.labels = {}
        current_addr = 0
        parsed = []  # (line_num, label, mnemonic, args, addr)

        for line_num, line in enumerate(lines, 1):
            try:
                label, mnemonic, args = self.tokenize_line(line)

                # Регистрируем метку
                if label:
                    self.labels[label] = current_addr

                if mnemonic is None:
                    parsed.append((line_num, label, None, [], current_addr))
                    continue

                # Директива END — прекращаем парсинг
                if mnemonic == 'END':
                    parsed.append((line_num, label, 'END', [], current_addr))
                    break

                # Директива ORG — устанавливаем адрес
                if mnemonic == 'ORG':
                    current_addr = self.parse_number(args[0])
                    if label:
                        self.labels[label] = current_addr
                    parsed.append((line_num, label, 'ORG', args, current_addr))
                    continue

                # Директива EQU — присваиваем значение метке
                if mnemonic == 'EQU':
                    if label:
                        self.labels[label] = self.parse_number(args[0])
                    parsed.append((line_num, label, 'EQU', args, current_addr))
                    continue

                # Директивы DB / DW
                if mnemonic in ('DB', 'DW'):
                    size = self._directive_size(mnemonic, args)
                    parsed.append((line_num, label, mnemonic, args, current_addr))
                    current_addr += size
                    continue

                # Обычная инструкция — находим форму и вычисляем размер
                form = self._find_form(mnemonic, args)
                size = self._form_size(form[0])
                parsed.append((line_num, label, mnemonic, args, current_addr))
                current_addr += size

            except Exception as e:
                print(f"Ошибка на строке {line_num} (проход 1): {e}")
                sys.exit(1)

        # ════════════════════════════════════════════════════════════
        # ВТОРОЙ ПРОХОД: генерация машинного кода
        # ════════════════════════════════════════════════════════════
        binary_output = bytearray()

        for line_num, label, mnemonic, args, addr in parsed:
            try:
                if mnemonic is None or mnemonic in ('ORG', 'EQU', 'END'):
                    continue

                if mnemonic in ('DB', 'DW'):
                    binary_output.extend(self._encode_directive(mnemonic, args))
                    continue

                form = self._find_form(mnemonic, args)
                machine_code = self.encode(form, args, addr)
                binary_output.extend(machine_code)

            except Exception as e:
                print(f"Ошибка на строке {line_num} (проход 2): {e}")
                sys.exit(1)

        return bytes(binary_output)

    # ─── Утилита: вывод всех поддерживаемых инструкций ──────────────────

    def list_instructions(self):
        """Выводит все поддерживаемые инструкции (для справки)."""
        print("═" * 50)
        print("  Поддерживаемые инструкции 8051")
        print("═" * 50)
        for mnemonic in sorted(self._forms.keys()):
            forms = self._forms[mnemonic]
            for operands, opcode, _ in forms:
                ops_str = ', '.join(operands) if operands else ''
                size = self._form_size(operands)
                print(f"  {mnemonic:6s} {ops_str:25s}  → 0x{opcode:02X}  ({size} байт)")
        print("═" * 50)


# ╔══════════════════════════════════════════════════════════════════════╗
# ║  ТОЧКА ВХОДА                                                       ║
# ╚══════════════════════════════════════════════════════════════════════╝

if __name__ == '__main__':
    # Входной код на ассемблере 8051
    asm_code = """
   CLR A
DEC A
DEC R7
    """

    compiler = Assembler8051()
    binary_data = compiler.assemble(asm_code)

    # Сохраняем в bin файл
    output_filename = "program.bin"
    with open(output_filename, "wb") as f:
        f.write(binary_data)

    print(f"Трансляция завершена! Файл '{output_filename}' успешно создан.")
    print("Дамп скомпилированных байт (в HEX):", binary_data.hex().upper())