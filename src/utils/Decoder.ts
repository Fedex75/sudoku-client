export function decodeMissionString(_: string): string {
    const encoder = '.:;!$%&()*+,-/<=>?@abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ[]^_`{}|~#';
    let result = '';
    const numbers = ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9'];
    for (let i = 0; i < _.length; i++) {
        if (numbers.includes(_[i])) result += _[i];
        else {
            const index = encoder.indexOf(_[i]);
            if (index === -1) return '';
            for (let n = 0; n < index + 1; n++) result += '0';
        }
    }
    return result;
}

export type KenkenOperator = '+' | '-' | '*' | '/';

export type KenkenCageData = {
    // Cell indices in row-major order (index = y * size + x), matching
    // `givens` and `solution` below. A cage with a single cell is a "given":
    // its target always equals that cell's own solved digit.
    cells: number[];
    operator: KenkenOperator;
    target: number;
};

export type DecodedKenkenMission = {
    size: number;
    givens: number[];   // length size*size, row-major, 0 = blank
    solution: number[]; // length size*size, row-major, 1..size
    cages: KenkenCageData[];
};

// Same alphabet used by export_to_missions.py's CAGE_ALPHABET -- a cage's
// position in this string is its index into the operator/target list parsed
// out of the mission's cageClues field below.
const KENKEN_CAGE_ALPHABET = '0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ';

/**
 * Decodes a kenken mission string: "{n} {givensRLE} {solutionFlat} {cageIdsFlat} {cageClues}".
 * See scripts/export_to_missions.py for the full format writeup.
 */
export function decodeKenkenMission(mission: string): DecodedKenkenMission {
    const [nStr, encodedGivens, solutionFlat, cageIdsFlat, cageClues] = mission.split(' ');
    const size = Number.parseInt(nStr);

    const givens = decodeMissionString(encodedGivens).split('').map(Number);
    const solution = solutionFlat.split('').map(Number);

    // cageClues has no separator between entries: an operator character
    // (never a digit) always starts a new entry, so it can be parsed by
    // scanning for operator/digit-run boundaries alone, e.g. "+11*336+16".
    const clues: { operator: KenkenOperator; target: number; }[] = [];
    let i = 0;
    while (i < cageClues.length) {
        const operator = cageClues[i] as KenkenOperator;
        i++;
        let j = i;
        while (j < cageClues.length && cageClues[j] >= '0' && cageClues[j] <= '9') j++;
        clues.push({ operator, target: Number.parseInt(cageClues.slice(i, j)) });
        i = j;
    }

    const cellsByChar = new Map<string, number[]>();
    for (let cellIndex = 0; cellIndex < cageIdsFlat.length; cellIndex++) {
        const ch = cageIdsFlat[cellIndex];
        if (!cellsByChar.has(ch)) cellsByChar.set(ch, []);
        cellsByChar.get(ch)!.push(cellIndex);
    }

    const cages: KenkenCageData[] = [];
    for (const [ch, cells] of cellsByChar) {
        const clue = clues[KENKEN_CAGE_ALPHABET.indexOf(ch)];
        cages.push({ cells, operator: clue.operator, target: clue.target });
    }

    return { size, givens, solution, cages };
}
