import { Cell, KenkenCage } from '../../../utils/Cell';
import { UseHistory } from '../../../utils/DataTypes';
import { decodeKenkenMission } from '../../../utils/Decoder';
import { ClassicBoard } from '../classic/ClassicBoard';

export class KenkenBoard extends ClassicBoard {
    public cages: KenkenCage[] = [];

    protected getDataFromMission(): void {
        const data = decodeKenkenMission(this.mission);

        this._nSquares = data.size;
        this._solution = data.solution.join('');
    }

    get calculatorValue(): number {
        // Not implemented because the calculator doesn't apply for KenKen
        return 0;
    }

    @UseHistory
    public setValue(params: { of: Cell | Set<Cell>, to: number, causedByUser: boolean; }): void {
        super.setValue({ of: params.of, to: params.to, causedByUser: false });

        const cells = (params.of instanceof Cell) ? [params.of] : [...params.of];
        for (const cage of cells.map(cell => cell.kenkenCage)) {
            if (!cage) continue;
            this.solveLastInCage(cage);
        }
    }

    public restart(): void {
        super.restart();
        for (const cage of this.cages) this.solveLastInCage(cage);
        this.recreatePossibleValuesCache();
        this.triggerValuesChanged(false);
    }

    private solveLastInCage(cage: KenkenCage) {
        if (!this._settings.kenkenAutoSolveLastInCage || this._nSquares <= 3) return; // TODO: replace the this._nSquares <= 3 check with settings override

        let values: number[] = [...cage.members].map(cell => cell.value).filter(val => val > 0);
        if (values.length !== cage.members.size - 1) return;

        const missingCell = [...cage.members].find(cell => cell.value === 0);
        if (!missingCell) return;

        let missingValue = 0;

        switch (cage.operator) {
            case '*':
                missingValue = cage.target / (values.reduce((a, b) => a * b, 1));
                break;
            case '+':
                missingValue = cage.target - (values.reduce((a, b) => a + b, 0));
                break;
            case '-':
                // Ambiguous
                break;
            case '/':
                // Ambiguous
                break;
        }

        if (missingValue > 0) this.setValue({ of: missingCell, to: missingValue, causedByUser: false });
    }

    protected createBoardGeometry(): void {
        super.createBoardGeometry();
        const data = decodeKenkenMission(this.mission);

        this.cages = [];
        for (const cage of data.cages) {
            const newCage: KenkenCage = {
                members: new Set(),
                target: cage.target,
                error: false,
                operator: cage.operator,
            };
            for (const cellIndex of cage.cells) {
                const x = cellIndex % this.nSquares;
                const y = Math.floor((cellIndex - x) / this.nSquares);
                const cell = this.get({ x, y });
                if (!cell) continue;
                newCage.members.add(cell);
                cell.kenkenCage = newCage;
            }
            this.cages.push(newCage);
        }

        for (const cell of this.allCells) {
            if (cell.cage) cell.visibleCells = cell.visibleCells.union(cell.cage.members).difference(new Set([cell]));
        }

        for (const cage of this.cages) this.solveLastInCage(cage);
    }

    protected checkErrors(): void {
        super.checkErrors();

        for (const cage of this.cages) {
            cage.error = false;
            const values = [...cage.members].map(cell => cell.value).filter(val => val > 0);
            if (values.length < cage.members.size) continue;

            let hasError = false;
            switch (cage.operator) {
                case '*':
                    if (values.reduce((a, b) => a * b, 1) !== cage.target) hasError = true;
                    break;
                case '+':
                    if (values.reduce((a, b) => a + b, 0) !== cage.target) hasError = true;
                    break;
                case '-':
                    if (values.length === 2 && Math.abs(values[0] - values[1]) !== cage.target) hasError = true;
                    break;
                case '/':
                    if (values.length === 2 && (values[0] / values[1]) !== cage.target && (values[1] / values[0]) !== cage.target) hasError = true;
                    break;
            }

            if (hasError) {
                if (this._settings.showErrors && this._settings.showLogicErrors && this._settings.kenkenShowCageErrors) cage.error = true;
                this._hasErrors = true;
            }
        }
    }
}
